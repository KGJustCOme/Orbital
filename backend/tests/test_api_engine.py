"""Engine + API integration tests (offline: FakeMarket supplies fixture candles)."""
import asyncio
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.core.engine import OrbitalCore
from app.database.db import Database
from app.main import create_app

from .conftest import FakeMarket, TF_MS


@pytest.fixture
def client(tmp_path):
    app = create_app(db_path=str(tmp_path / "api.db"), autostart=True, market_factory=FakeMarket)
    with TestClient(app) as c:
        for _ in range(50):
            if c.get("/api/status").json()["state"] == "running":
                break
            asyncio.run(asyncio.sleep(0.05))
        yield c


def test_status_and_health(client):
    s = client.get("/api/status").json()
    assert s["state"] == "running" and s["simulation_only"] is True
    assert len(s["strategies_active"]) == 5
    h = client.get("/api/health").json()
    assert h["ok"] and h["db"] == "ok"


def test_engine_controls(client):
    assert client.post("/api/engine/pause").json()["state"] == "paused"
    assert client.post("/api/engine/resume").json()["state"] == "running"
    assert client.post("/api/engine/stop").json()["state"] == "stopped"
    client.post("/api/engine/start")
    for _ in range(50):
        if client.get("/api/status").json()["state"] == "running":
            break
        asyncio.run(asyncio.sleep(0.05))
    assert client.get("/api/status").json()["state"] == "running"
    assert client.post("/api/engine/explode").status_code == 422


def test_scanner_and_candles(client):
    rows = client.get("/api/market/scanner").json()
    assert {r["symbol"] for r in rows} >= {"BTC/USDT", "ETH/USDT"}
    btc = next(r for r in rows if r["symbol"] == "BTC/USDT")
    assert btc["ticker"]["source"] == "test-fixture" and btc["analysis"]["available"]
    assert "rsi" in btc["analysis"] and btc["analysis"]["trend"]["state"]
    d = client.get("/api/market/candles", params={"symbol": "BTC/USDT", "timeframe": "5m", "limit": 200}).json()
    assert len(d["candles"]) == 200 and len(d["indicators"]["rsi"]) == 200
    assert d["source"] == "test-fixture"
    assert client.get("/api/market/candles", params={"symbol": "BTC/USDT", "timeframe": "7m"}).status_code == 400


def test_strategies_update_and_validation(client):
    rows = client.get("/api/strategies").json()
    assert {r["id"] for r in rows} >= {"ma_crossover", "bollinger"}
    r = client.put("/api/strategies/ma_crossover", json={"params": {"fast": 5}, "trade": False})
    assert r.status_code == 200
    ma = next(x for x in r.json() if x["id"] == "ma_crossover")
    assert ma["params"]["fast"] == 5 and ma["trade"] is False
    assert client.put("/api/strategies/ma_crossover", json={"params": {"nope": 1}}).status_code == 400
    assert client.put("/api/strategies/unknown", json={}).status_code == 404


def test_settings_validation(client):
    s = client.get("/api/settings").json()["settings"]
    s["risk"]["max_drawdown_pct"] = 12
    assert client.put("/api/settings", json=s).status_code == 200
    assert client.get("/api/settings").json()["settings"]["risk"]["max_drawdown_pct"] == 12
    bad = dict(s, market={**s["market"], "symbols": ["NOSLASH"]})
    assert client.put("/api/settings", json=bad).status_code == 422


def test_paper_endpoints_and_reset(client):
    acc = client.get("/api/paper/account").json()
    assert acc["simulated"] is True and acc["initial_balance"] == 10_000
    assert client.post("/api/paper/reset", json={"confirm": False}).status_code == 400
    acc = client.post("/api/paper/reset", json={"confirm": True, "initial_balance": 5000}).json()
    assert acc["equity"] == pytest.approx(5000)
    assert client.get("/api/paper/closed").json()["stats"]["trades"] == 0


def test_risk_pause_resume_and_events(client):
    assert client.post("/api/risk/pause", json={"reason": "test"}).json()["trading_paused"]
    r = client.get("/api/risk").json()
    assert r["trading_paused"] and r["events"][0]["kind"] == "manual_pause"
    assert not client.post("/api/risk/resume").json()["trading_paused"]


def test_backtest_endpoint(client):
    r = client.post("/api/backtests", json={"symbol": "BTC/USDT", "timeframe": "1h", "strategy": "macd_trend",
                                            "bars": 800})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "in_sample" in body and "out_of_sample" in body and body["id"]
    assert client.get(f"/api/backtests/{body['id']}").json()["strategy"] == "macd_trend"
    assert client.get("/api/backtests").json()[0]["id"] == body["id"]


def test_logs_and_websocket(client):
    logs = client.get("/api/logs").json()
    assert any("ORBITAL CORE running" in l["message"] for l in logs)
    with client.websocket_connect("/ws") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello" and hello["data"]["status"]["state"] == "running"
        assert hello["data"]["account"]["simulated"] is True


def test_frontend_is_served_when_built(client):
    from app.config import FRONTEND_DIST
    if not (FRONTEND_DIST / "index.html").exists():
        pytest.skip("frontend not built")
    for path in ("/", "/signals", "/risk"):           # SPA routes fall back to index.html
        r = client.get(path)
        assert r.status_code == 200 and "<div id=\"root\">" in r.text
    assert client.get("/api/does-not-exist").status_code == 404


def test_engine_pipeline_generates_signals_and_trades(tmp_path):
    """Feed closed candles through the engine and check signals, simulated trades and persistence."""
    async def run():
        db = Database(tmp_path / "e.db")
        core = OrbitalCore(db, market_factory=FakeMarket)
        core.settings.simulation.min_signal_score = 0
        core.settings.market.symbols = ["BTC/USDT"]
        await core.start()
        for _ in range(100):
            if core.state == "running":
                break
            await asyncio.sleep(0.02)
        m = core.market
        base = m.buffers["BTC/USDT"]
        # replay a different fixture path bar by bar
        from .conftest import make_candles
        path = make_candles(260, seed=99, symbol="BTC/USDT")
        last = base[-1]
        for i, c in enumerate(path):
            c = replace(c, open_time=last.open_time + (i + 1) * TF_MS, close_time=last.open_time + (i + 2) * TF_MS - 1)
            m.tickers["BTC/USDT"] = replace(m.tickers["BTC/USDT"], price=c.close)
            await m.push_candle(c)
        sigs = core.repo.list_signals(1000)
        assert sigs, "engine produced no signals"
        statuses = {s["status"] for s in sigs}
        assert "executed" in statuses
        assert all(s["status"] != "pending" for s in sigs)
        trades = db.query("SELECT * FROM trades")
        assert trades and all(t["fee"] > 0 for t in trades)
        acc = core.account()
        assert acc["equity"] == pytest.approx(acc["cash"] + acc["positions_value"])
        await core.stop()
        # recovery: a new core restores the same account state
        core2 = OrbitalCore(db, market_factory=FakeMarket)
        assert core2.broker.cash == pytest.approx(core.broker.cash)
        assert set(core2.broker.positions) == set(core.broker.positions)
        db.close()
    asyncio.run(run())


def test_art_listing(tmp_path, monkeypatch):
    import app.main as m
    art = tmp_path / "art"
    art.mkdir()
    (art / "b girl.png").write_bytes(b"x")
    (art / "a.jpg").write_bytes(b"x")
    (art / "notes.txt").write_text("ignored")
    monkeypatch.setattr(m, "ART_DIR", art)
    app = m.create_app(db_path=str(tmp_path / "art.db"), autostart=False)
    from fastapi.testclient import TestClient
    with TestClient(app) as c:
        r = c.get("/api/art")
        assert r.status_code == 200
        assert r.json() == [{"name": "a", "url": "/art/a.jpg"}, {"name": "b girl", "url": "/art/b%20girl.png"}]
