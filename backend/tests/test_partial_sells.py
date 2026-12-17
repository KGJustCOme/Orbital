"""Phase C (second mission): partial sells of simulated positions.

Hand-checked numbers use fee 0.1 % per side, no slippage, initial balance 1 000 USDT.
Model: the sold quantity becomes a NEW closed position row (its share of the entry fee and risk,
its own exit fee and realized P&L); the open row keeps the rest. History is never rewritten.
"""
import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

from app.config import SimulationSettings
from app.database.db import Database
from app.database.repository import Repository
from app.main import create_app
from app.paper_trading.broker import OrderRejected, PaperBroker

from .conftest import FakeMarket
from .test_api_orders import buy, wait_running

NOSLIP = SimulationSettings(initial_balance=1_000, fee_rate=0.001, slippage_bps=0, min_order_value=1)


def identity(b: PaperBroker) -> None:
    acc = b.account_dict()
    assert acc["equity"] == pytest.approx(acc["cash"] + acc["positions_value"], abs=1e-9)
    assert acc["equity"] == pytest.approx(acc["initial_balance"] + acc["realized_pnl"] + acc["unrealized_pnl"],
                                          abs=1e-9)


def test_sell_25_percent_known_numbers():
    b = PaperBroker.new(NOSLIP)
    p = b.open_manual_position("X/USDT", 10.0, 1, notional=100.0, max_value=1_000)   # 10 units, fee 0.10
    part, rest = b.reduce_position(p.id, 2.5, 12.0, 2, "manual partial sell")
    # part: 2.5 units, entry fee share 0.025, cost 25.025 ; exit value 30, fee 0.03 ; pnl = 30 - 0.03 - 25.025
    assert part.status == "closed" and part.qty == pytest.approx(2.5)
    assert part.entry_fee == pytest.approx(0.025) and part.exit_fee == pytest.approx(0.03)
    assert part.realized_pnl == pytest.approx(4.945)
    assert part.return_pct == pytest.approx(4.945 / 25.025 * 100)
    # remaining: 7.5 units at the SAME entry price, entry fee 0.075 -> cost basis 75.075
    assert rest is p and rest.status == "open" and rest.qty == pytest.approx(7.5)
    assert rest.entry_price == 10.0 and rest.entry_fee == pytest.approx(0.075)
    assert rest.cost_basis == pytest.approx(75.075)
    assert rest.unrealized_pnl() == pytest.approx(7.5 * 12 - 75.075)          # 14.925
    assert b.cash == pytest.approx(1_000 - 100.10 + 30 - 0.03)                # 929.87
    assert b.fees_paid == pytest.approx(0.13) and b.realized_pnl == pytest.approx(4.945)
    identity(b)


def test_successive_partials_then_close_rest_equal_one_full_close():
    """Selling in pieces at one price must give exactly the same totals as one full sale."""
    a, b = PaperBroker.new(NOSLIP), PaperBroker.new(NOSLIP)
    pa = a.open_manual_position("X/USDT", 10.0, 1, notional=100.0, max_value=1_000)
    pb = b.open_manual_position("X/USDT", 10.0, 1, notional=100.0, max_value=1_000)
    a.close_position(pa.id, 12.0, 2, "full")
    b.reduce_position(pb.id, 2.5, 12.0, 2, "p1")
    b.reduce_position(pb.id, 2.5, 12.0, 3, "p2")
    last, rest = b.reduce_position(pb.id, pb.qty, 12.0, 4, "rest")           # sells the remainder -> closes
    assert rest is None and last.id == pb.id and last.status == "closed" and not b.positions
    assert b.cash == pytest.approx(a.cash, abs=1e-9)
    assert b.realized_pnl == pytest.approx(a.realized_pnl, abs=1e-9)
    assert b.fees_paid == pytest.approx(a.fees_paid, abs=1e-9)
    assert sum(p.realized_pnl for p in b.closed) == pytest.approx(a.realized_pnl, abs=1e-9)
    assert sum(p.entry_fee for p in b.closed) == pytest.approx(0.10, abs=1e-12)  # entry fee charged once in total
    identity(b)


@pytest.mark.parametrize("qty,msg", [(0, "positive"), (-1, "positive"), (float("nan"), "positive"),
                                     (float("inf"), "positive"), (10.5, "exceeds")])
def test_invalid_quantities_are_rejected_without_side_effects(qty, msg):
    b = PaperBroker.new(NOSLIP)
    p = b.open_manual_position("X/USDT", 10.0, 1, notional=100.0, max_value=1_000)
    before = (b.cash, b.fees_paid, b.realized_pnl, p.qty, p.entry_fee, len(b.fills))
    with pytest.raises(OrderRejected, match=msg):
        b.reduce_position(p.id, qty, 12.0, 2, "x")
    assert (b.cash, b.fees_paid, b.realized_pnl, p.qty, p.entry_fee, len(b.fills)) == before


def test_dust_rules():
    b = PaperBroker.new(NOSLIP)
    p = b.open_manual_position("X/USDT", 10.0, 1, notional=100.0, max_value=1_000)
    with pytest.raises(OrderRejected, match="below the minimum order value"):
        b.reduce_position(p.id, 0.05, 10.0, 2, "x")            # 0.50 USDT < 1 USDT minimum
    with pytest.raises(OrderRejected, match="sell 100% instead"):
        b.reduce_position(p.id, 9.95, 10.0, 2, "x")            # leaves 0.05 units = 0.50 USDT
    # float noise around the full quantity counts as a full close, never leaves dust behind
    part, rest = b.reduce_position(p.id, p.qty * (1 + 5e-10), 10.0, 3, "x")
    assert rest is None and not b.positions


@pytest.mark.parametrize("price,notional,qty", [
    (0.00001234, 50.0, 1_000_000.0),        # micro-priced asset: huge quantity
    (97_123.45, 500.0, 0.001),              # BTC-like: tiny quantity
])
def test_precision_for_very_different_assets(price, notional, qty):
    b = PaperBroker.new(SimulationSettings(initial_balance=1_000, fee_rate=0.001, slippage_bps=5,
                                           min_order_value=1))
    p = b.open_manual_position("X/USDT", price, 1, notional=notional, max_value=1_000)
    sell = min(qty, p.qty / 3)
    part, rest = b.reduce_position(p.id, sell, price, 2, "x")
    assert part.qty + rest.qty == pytest.approx(notional / b.buy_fill_price(price), rel=1e-12)
    assert part.entry_fee + rest.entry_fee == pytest.approx(notional * 0.001, rel=1e-12)
    identity(b)


def test_rollback_when_the_database_fails(tmp_path, monkeypatch):
    db = Database(tmp_path / "p.db")
    repo = Repository(db)
    b = PaperBroker.new(NOSLIP, repo, ts=1)
    p = b.open_manual_position("X/USDT", 10.0, 1, notional=100.0, max_value=1_000)
    n_pos = db.query_one("SELECT COUNT(*) n FROM positions")["n"]
    before = (b.cash, b.fees_paid, b.realized_pnl, p.qty, p.entry_fee)
    monkeypatch.setattr(repo, "insert_position_split",
                        lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("disk full")))
    with pytest.raises(sqlite3.OperationalError):
        b.reduce_position(p.id, 4.0, 12.0, 2, "x")
    assert (b.cash, b.fees_paid, b.realized_pnl, b.positions[p.id].qty, b.positions[p.id].entry_fee) == before
    assert db.query_one("SELECT COUNT(*) n FROM positions")["n"] == n_pos
    assert db.query_one("SELECT qty FROM positions WHERE id=?", (p.id,))["qty"] == pytest.approx(10.0)
    assert db.query_one("SELECT COUNT(*) n FROM trades WHERE side='SELL'")["n"] == 0
    db.close()


# ------------------------------------------------------------------ API
def coid():
    return "ps-" + uuid.uuid4().hex[:16]


def sell(c, pid, key=None, **kw):
    return c.post("/api/paper/orders", json={"client_order_id": key or coid(), "symbol": "BTC/USDT", "side": "SELL",
                                              "position_id": pid, **kw})


@pytest.fixture
def client(tmp_path):
    app = create_app(db_path=str(tmp_path / "ps.db"), autostart=True, market_factory=FakeMarket)
    with TestClient(app) as c:
        wait_running(c)
        yield c


def test_api_partial_sell_flow_and_idempotency(client):
    o = buy(client, 400.0).json()
    pid = o["position_id"]
    qty0 = client.get("/api/paper/positions").json()[0]["qty"]
    key = coid()
    r = sell(client, pid, key=key, percent=25)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["partial"] is True and d["closed_position_id"] != pid
    assert d["remaining_qty"] == pytest.approx(qty0 * 0.75)
    cash_after = d["account"]["cash"]
    again = sell(client, pid, key=key, percent=25)                     # double click / retry
    assert again.status_code == 200 and again.json()["duplicate"] is True
    assert again.json()["closed_position_id"] == d["closed_position_id"]
    assert client.get("/api/paper/account").json()["cash"] == pytest.approx(cash_after)
    assert client.get("/api/paper/positions").json()[0]["qty"] == pytest.approx(qty0 * 0.75)
    closed = client.get("/api/paper/closed").json()
    assert closed["total"] == 1 and closed["positions"][0]["partial_of"] == pid
    r = sell(client, pid, qty=qty0 * 0.25)                             # by quantity
    assert r.status_code == 201 and r.json()["remaining_qty"] == pytest.approx(qty0 * 0.5)
    r = sell(client, pid)                                              # no qty/percent: the rest
    assert r.status_code == 201 and r.json()["partial"] is False and r.json()["remaining_qty"] == 0.0
    assert client.get("/api/paper/positions").json() == []
    assert client.get("/api/paper/closed").json()["total"] == 3
    acc = client.get("/api/paper/account").json()
    assert acc["equity"] == pytest.approx(acc["initial_balance"] + acc["realized_pnl"], abs=1e-6)


def test_api_rejections_are_recorded(client):
    pid = buy(client, 300.0).json()["position_id"]
    qty0 = client.get("/api/paper/positions").json()[0]["qty"]
    cash = client.get("/api/paper/account").json()["cash"]
    r = sell(client, pid, qty=qty0 * 2)
    assert r.status_code == 409 and "exceeds" in r.json()["detail"]
    for bad in ({"qty": 0}, {"qty": -1}, {"percent": 0}, {"percent": 101}, {"qty": 1, "percent": 10}):
        assert sell(client, pid, **bad).status_code == 422, bad
    assert client.post("/api/paper/orders", json={"client_order_id": coid(), "symbol": "BTC/USDT", "side": "BUY",
                                                   "notional": 100, "percent": 10}).status_code == 422
    assert client.get("/api/paper/account").json()["cash"] == pytest.approx(cash)      # rejections cost nothing
    orders = client.get("/api/paper/orders").json()
    assert orders[0]["status"] == "rejected" and "exceeds" in orders[0]["reason"]


def test_partial_sell_persists_after_restart(tmp_path):
    path = tmp_path / "ps.db"
    with TestClient(create_app(db_path=str(path), autostart=True, market_factory=FakeMarket)) as c:
        wait_running(c)
        pid = buy(c, 400.0).json()["position_id"]
        sell(c, pid, percent=40)
        before_acc = c.get("/api/paper/account").json()
        before_pos = c.get("/api/paper/positions").json()[0]
    with TestClient(create_app(db_path=str(path), autostart=True, market_factory=FakeMarket)) as c:
        wait_running(c)
        pos = c.get("/api/paper/positions").json()[0]
        assert pos["id"] == pid and pos["qty"] == pytest.approx(before_pos["qty"])
        assert pos["entry_fee"] == pytest.approx(before_pos["entry_fee"])
        acc = c.get("/api/paper/account").json()
        for k in ("cash", "realized_pnl", "fees_paid"):
            assert acc[k] == pytest.approx(before_acc[k]), k
        split = c.app.state.core.repo.splits_of(pid)
        assert len(split) == 1 and split[0]["qty"] == pytest.approx(before_pos["qty"] / 0.6 * 0.4)
