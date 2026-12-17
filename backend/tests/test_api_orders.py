"""Manual PAPER orders through the API (offline: FakeMarket supplies fixture prices).

Covers: fills and their accounting, idempotency (retry / double click / concurrent submit),
rejections stored with their reason, stale or missing prices, the risk engine, a DB failure in
the middle of an order, persistence across a restart, hostile inputs and the uniform 500 handler.
"""
import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.database.db import LATEST_SCHEMA

from .conftest import FakeMarket


def wait_running(c: TestClient) -> None:
    for _ in range(100):
        if c.get("/api/status").json()["state"] == "running":
            return
        asyncio.run(asyncio.sleep(0.05))
    raise AssertionError("engine did not start")


@pytest.fixture
def client(tmp_path):
    app = create_app(db_path=str(tmp_path / "orders.db"), autostart=True, market_factory=FakeMarket)
    with TestClient(app) as c:
        wait_running(c)
        yield c


def coid() -> str:
    return "t-" + uuid.uuid4().hex[:16]


def buy(c, notional=500.0, symbol="BTC/USDT", key=None, **extra):
    return c.post("/api/paper/orders", json={"client_order_id": key or coid(), "symbol": symbol, "side": "BUY",
                                              "notional": notional, **extra})


def test_buy_then_sell_accounting(client):
    acc0 = client.get("/api/paper/account").json()
    core = client.app.state.core
    price = core.market.tickers["BTC/USDT"].price
    r = buy(client, 1_000.0)
    assert r.status_code == 201, r.text
    o = r.json()
    assert o["status"] == "filled" and o["simulated"] is True and o["duplicate"] is False
    assert o["ref_price"] == pytest.approx(price) and o["price_source"] == "test-fixture"
    fee_rate = core.settings.simulation.fee_rate
    acc1 = client.get("/api/paper/account").json()
    assert acc1["cash"] == pytest.approx(acc0["cash"] - 1_000.0 * (1 + fee_rate))
    pos = next(p for p in client.get("/api/paper/positions").json() if p["id"] == o["position_id"])
    assert pos["strategy"] == "manual" and pos["price_stale"] is False
    fills = client.get("/api/paper/trades", params={"limit": 5}).json()
    assert fills[0]["side"] == "BUY" and fills[0]["reason"] == "manual paper order"
    assert fills[0]["value"] == pytest.approx(1_000.0)

    r = client.post("/api/paper/orders", json={"client_order_id": coid(), "symbol": "BTC/USDT", "side": "SELL",
                                               "position_id": o["position_id"]})
    assert r.status_code == 201, r.text
    acc2 = client.get("/api/paper/account").json()
    closed = client.get("/api/paper/closed").json()["positions"]
    mine = next(p for p in closed if p["id"] == o["position_id"])
    assert mine["exit_reason"] == "manual close"
    # single source of truth: equity = initial + realized + unrealized, cash moved by the realized P&L
    assert acc2["equity"] == pytest.approx(acc2["initial_balance"] + acc2["realized_pnl"] + acc2["unrealized_pnl"])
    assert acc2["realized_pnl"] - acc1["realized_pnl"] == pytest.approx(mine["realized_pnl"])
    # round trip at the same price loses exactly 2 fees + 2 slippages
    slip = core.settings.simulation.slippage_bps / 10_000
    qty = 1_000.0 / (price * (1 + slip))
    exit_value = qty * price * (1 - slip)
    assert mine["realized_pnl"] == pytest.approx(exit_value * (1 - fee_rate) - 1_000.0 * (1 + fee_rate))


def test_retry_and_double_click_execute_once(client):
    key = coid()
    first = buy(client, 300.0, key=key)
    assert first.status_code == 201
    n_trades = len(client.get("/api/paper/trades").json())
    cash = client.get("/api/paper/account").json()["cash"]
    again = buy(client, 300.0, key=key)
    assert again.status_code == 200 and again.json()["duplicate"] is True
    assert again.json()["id"] == first.json()["id"]
    assert len(client.get("/api/paper/trades").json()) == n_trades
    assert client.get("/api/paper/account").json()["cash"] == pytest.approx(cash)


def test_concurrent_duplicate_submissions(client):
    core = client.app.state.core
    req = {"client_order_id": coid(), "symbol": "ETH/USDT", "side": "BUY", "notional": 200.0,
           "position_id": None, "stop_price": None, "take_profit": None}

    async def both():
        return await asyncio.gather(core.place_manual_order(dict(req)), core.place_manual_order(dict(req)))

    # run on the app's own loop through the portal so the engine lock is shared
    (a, da), (b, db_) = client.portal.call(both)
    assert {da, db_} == {False, True} and a["id"] == b["id"]
    rows = core.db.query("SELECT COUNT(*) n FROM paper_orders WHERE client_order_id=?", (req["client_order_id"],))
    assert rows[0]["n"] == 1
    assert sum(1 for p in core.broker.positions.values() if p.symbol == "ETH/USDT" and p.strategy == "manual") == 1


def test_rejections_are_stored_with_reason(client):
    r = buy(client, 10_000_000.0)                       # above the risk allowance / cash
    assert r.status_code == 409
    assert "allowance" in r.json()["detail"] or "cash" in r.json()["detail"]
    r2 = client.post("/api/paper/orders", json={"client_order_id": coid(), "symbol": "BTC/USDT", "side": "SELL",
                                                "position_id": 999_999})
    assert r2.status_code == 409 and "no open simulated position" in r2.json()["detail"]
    orders = client.get("/api/paper/orders").json()
    assert [o["status"] for o in orders[:2]] == ["rejected", "rejected"]
    assert all(o["reason"] for o in orders[:2])
    # replaying a rejected order returns the same stored rejection
    again = client.post("/api/paper/orders", json=r2.json()["order"]["request"])
    assert again.status_code == 409 and again.json()["order"]["duplicate"] is True


@pytest.mark.parametrize("body", [
    {"symbol": "BTC/USDT", "side": "BUY", "notional": 100},                                   # no client id
    {"client_order_id": "short", "symbol": "BTC/USDT", "side": "BUY", "notional": 100},       # too short
    {"client_order_id": "x'; DROP TABLE trades;--", "symbol": "BTC/USDT", "side": "BUY", "notional": 100},
    {"client_order_id": "abcdefgh1", "symbol": "BTC/USDT", "side": "BUY"},                     # no notional
    {"client_order_id": "abcdefgh2", "symbol": "BTC/USDT", "side": "BUY", "notional": -5},
    {"client_order_id": "abcdefgh3", "symbol": "BTC/USDT", "side": "BUY", "notional": 0},
    {"client_order_id": "abcdefgh4", "symbol": "BTC/USDT", "side": "SELL"},                    # no position
    {"client_order_id": "abcdefgh5", "symbol": "BTC/USDT", "side": "SELL", "position_id": 1, "notional": 5},
    {"client_order_id": "abcdefgh6", "symbol": "BTC/USDT", "side": "SHORT", "notional": 100},
    {"client_order_id": "abcdefgh7", "symbol": "BTC/USDT", "side": "BUY", "notional": "1e999"},
])
def test_invalid_bodies_are_422_and_change_nothing(client, body):
    before = client.get("/api/paper/account").json()["cash"]
    r = client.post("/api/paper/orders", json=body)
    assert r.status_code == 422, r.text
    assert client.get("/api/paper/account").json()["cash"] == before
    assert client.get("/api/paper/orders").json() == []
    assert client.app.state.core.db.query_one("SELECT COUNT(*) n FROM trades")["n"] >= 0   # table still exists


def test_unknown_symbol_is_400(client):
    r = buy(client, 100.0, symbol="FAKE/USDT")
    assert r.status_code == 400 and "not a monitored symbol" in r.json()["detail"]


def test_stale_or_missing_price_is_rejected_never_invented(client, monkeypatch):
    core = client.app.state.core
    monkeypatch.setattr(core.market, "data_age_s", lambda s: 10_000.0)
    r = buy(client, 100.0)
    assert r.status_code == 409 and "stale" in r.json()["detail"]
    monkeypatch.setattr(core.market, "data_age_s", lambda s: None)
    r = buy(client, 100.0)
    assert r.status_code == 409 and "no market price" in r.json()["detail"]
    assert not any(p.strategy == "manual" for p in core.broker.positions.values())


def test_engine_stopped_rejects(client):
    client.post("/api/engine/stop")
    r = buy(client, 100.0)
    assert r.status_code == 409 and "not running" in r.json()["detail"]


def test_risk_pause_blocks_buy_but_allows_closing(client):
    o = buy(client, 200.0).json()
    client.post("/api/risk/pause", json={"reason": "test pause"})
    r = buy(client, 200.0, symbol="ETH/USDT")
    assert r.status_code == 409 and "risk engine" in r.json()["detail"] and "paused" in r.json()["detail"].lower()
    r = client.post("/api/paper/orders", json={"client_order_id": coid(), "symbol": "BTC/USDT", "side": "SELL",
                                               "position_id": o["position_id"]})
    assert r.status_code == 201


def test_db_failure_mid_order_keeps_memory_and_db_consistent(tmp_path, monkeypatch):
    app = create_app(db_path=str(tmp_path / "fail.db"), autostart=True, market_factory=FakeMarket)
    with TestClient(app, raise_server_exceptions=False) as c:
        wait_running(c)
        core = c.app.state.core
        cash = c.get("/api/paper/account").json()["cash"]

        def boom(rec):
            raise RuntimeError("disk full (simulated)")
        monkeypatch.setattr(core.repo, "insert_paper_order", boom)
        r = buy(c, 500.0)
        assert r.status_code == 500
        body = r.json()
        assert body["error_id"] and "Traceback" not in r.text and "disk full" not in r.text
        # the fill was rolled back in the DB and the broker was reloaded from it
        assert core.db.query_one("SELECT COUNT(*) n FROM positions WHERE strategy='manual'")["n"] == 0
        assert not any(p.strategy == "manual" for p in core.broker.positions.values())
        assert c.get("/api/paper/account").json()["cash"] == pytest.approx(cash)
        assert core.db.query_one("SELECT cash FROM account")["cash"] == pytest.approx(cash)


def test_orders_and_positions_persist_across_restart(tmp_path):
    path = str(tmp_path / "persist.db")
    key = coid()
    with TestClient(create_app(db_path=path, autostart=True, market_factory=FakeMarket)) as c:
        wait_running(c)
        o = buy(c, 400.0, key=key).json()
        acc = c.get("/api/paper/account").json()
    with TestClient(create_app(db_path=path, autostart=False, market_factory=FakeMarket)) as c:
        acc2 = c.get("/api/paper/account").json()
        assert acc2["cash"] == pytest.approx(acc["cash"]) and acc2["realized_pnl"] == pytest.approx(acc["realized_pnl"])
        pos = c.get("/api/paper/positions").json()
        assert [p["id"] for p in pos] == [o["position_id"]]
        assert pos[0]["price_stale"] is True and acc2["stale_positions"] == 1   # engine stopped: no live mark
        # the idempotency record survived the restart
        r = buy(c, 400.0, key=key)
        assert r.status_code == 200 and r.json()["duplicate"] is True


def test_health_reports_version_schema_and_dependencies(client):
    h = client.get("/api/health").json()
    assert h["ok"] is True and h["db"] == "ok" and h["schema_version"] == h["schema_expected"] == LATEST_SCHEMA
    assert h["version"] and h["simulation_only"] is True and h["market"]["connected"] is True
    assert "path" not in str(h).lower() and "F:" not in str(h)


def test_hostile_query_parameters(client):
    for params in ({"symbol": "BTC/USDT' OR '1'='1"}, {"symbol": "x; DROP TABLE trades"}):
        r = client.get("/api/paper/trades", params=params)
        assert r.status_code == 200 and r.json() == []
    r = client.get("/api/signals", params={"symbol": "' OR 1=1 --"})
    assert r.status_code == 200 and r.json() == []
    assert client.get("/api/paper/trades", params={"before_id": 0}).status_code == 422
    assert client.get("/api/paper/trades", params={"limit": 0}).status_code == 422
    assert client.app.state.core.db.integrity_check() == "ok"


def test_trades_pagination_is_stable(client):
    for sym in ("BTC/USDT", "ETH/USDT", "SOL/USDT"):
        assert buy(client, 150.0, symbol=sym).status_code == 201
    page1 = client.get("/api/paper/trades", params={"limit": 2}).json()
    page2 = client.get("/api/paper/trades", params={"limit": 2, "before_id": page1[-1]["id"]}).json()
    ids = [t["id"] for t in page1 + page2]
    assert ids == sorted(ids, reverse=True) and len(set(ids)) == len(ids)


def test_unhandled_error_is_uniform_500(tmp_path, monkeypatch):
    app = create_app(db_path=str(tmp_path / "e.db"), autostart=False, market_factory=FakeMarket)
    with TestClient(app, raise_server_exceptions=False) as c:
        monkeypatch.setattr(c.app.state.core.repo, "list_paper_orders",
                            lambda *a: (_ for _ in ()).throw(ValueError("secret internal detail")))
        r = c.get("/api/paper/orders")
        assert r.status_code == 500
        assert set(r.json()) == {"detail", "error_id"} and "secret internal detail" not in r.text


def test_closed_stats_cover_all_positions_not_the_page(client):
    """Regression: stats were computed over the returned page only (limit=1 -> win rate of 1 trade)."""
    for sym in ("BTC/USDT", "ETH/USDT", "SOL/USDT"):
        o = buy(client, 150.0, symbol=sym).json()
        r = client.post("/api/paper/orders", json={"client_order_id": coid(), "symbol": sym, "side": "SELL",
                                                   "position_id": o["position_id"]})
        assert r.status_code == 201
    full = client.get("/api/paper/closed", params={"limit": 5000}).json()
    page = client.get("/api/paper/closed", params={"limit": 1}).json()
    assert len(page["positions"]) == 1 and page["total"] == full["total"] == len(full["positions"]) >= 3
    assert page["stats"] == full["stats"]
    curves = client.get("/api/analytics/strategies").json()["curves"]
    manual = curves["manual"]
    assert len(manual) == sum(1 for p in full["positions"] if p["strategy"] == "manual")
    assert manual[-1]["pnl"] == pytest.approx(sum(p["realized_pnl"] for p in full["positions"]
                                                  if p["strategy"] == "manual"))


def test_reset_is_all_or_nothing(tmp_path, monkeypatch):
    app = create_app(db_path=str(tmp_path / "reset.db"), autostart=True, market_factory=FakeMarket)
    with TestClient(app, raise_server_exceptions=False) as c:
        wait_running(c)
        core = c.app.state.core
        o = buy(c, 300.0).json()
        acc = c.get("/api/paper/account").json()
        n_trades = core.db.query_one("SELECT COUNT(*) n FROM trades")["n"]
        real_save = core.repo.save_account
        calls = {"n": 0}

        def flaky(b, ts):
            calls["n"] += 1
            if calls["n"] == 2:            # 1st: closing the position; 2nd: creating the new account
                raise RuntimeError("disk full (simulated)")
            return real_save(b, ts)
        monkeypatch.setattr(core.repo, "save_account", flaky)
        r = c.post("/api/paper/reset", json={"confirm": True, "initial_balance": 5000})
        assert r.status_code == 500
        monkeypatch.setattr(core.repo, "save_account", real_save)
        # nothing changed: position still open, same cash, no extra fills, settings untouched
        assert core.db.query_one("SELECT COUNT(*) n FROM trades")["n"] == n_trades
        assert [p["id"] for p in c.get("/api/paper/positions").json()] == [o["position_id"]]
        assert c.get("/api/paper/account").json()["cash"] == pytest.approx(acc["cash"])
        assert core.settings.simulation.initial_balance == 10_000
        # and a real reset still works afterwards
        r = c.post("/api/paper/reset", json={"confirm": True, "initial_balance": 5000})
        assert r.status_code == 200 and r.json()["cash"] == 5000 and r.json()["open_positions"] == 0
