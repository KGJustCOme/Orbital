"""Phase 1 API: instruments catalog, sessions, FX rates/conversion; v1 behaviour unchanged."""
import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app.database.db import Database
from app.database.repository import Repository
from app.fx.models import FxRate
from app.main import create_app

from .conftest import FakeMarket


def wait_running(c):
    for _ in range(60):
        if c.get("/api/status").json()["state"] == "running":
            return
        asyncio.run(asyncio.sleep(0.05))


@pytest.fixture
def client(tmp_path):
    app = create_app(db_path=str(tmp_path / "api.db"), autostart=True, market_factory=FakeMarket)
    with TestClient(app) as c:
        wait_running(c)
        yield c


def test_instruments_full_catalog_nothing_available(client):
    body = client.get("/api/instruments").json()
    assert "permitted" in body["availability_rule"]
    insts = {i["id"]: i for i in body["instruments"]}
    assert {"FX:EURUSD", "FX:GBPUSD", "FX:USDJPY", "MTL:XAUUSD", "FUT:GC", "CDER:XAUUSDT",
            "IDX:NDX", "IDX:SPX", "FUT:NQ", "FUT:ES", "CRY:BTCUSDT"} <= set(insts)
    for i in insts.values():
        assert i["available"] is False and i["unavailable_reasons"]
        for lst in i["listings"]:
            for k in ("available", "unavailable_reasons", "provider", "license_status", "data_now",
                      "in_use_by_v1_engine", "quality"):
                assert k in lst
            assert lst["available"] is False


def test_instruments_engine_view_with_fake_market(client):
    btc = next(i for i in client.get("/api/instruments").json()["instruments"] if i["id"] == "CRY:BTCUSDT")
    binance = next(x for x in btc["listings"] if x["provider"] == "binance")
    assert binance["in_use_by_v1_engine"] is True
    assert binance["data_now"]["has_data"] is False and "test-fixture" in binance["data_now"]["reason"]
    eur = next(i for i in client.get("/api/instruments").json()["instruments"] if i["id"] == "FX:EURUSD")
    assert eur["listings"][0]["in_use_by_v1_engine"] is False


def test_instruments_when_engine_stopped(client):
    client.post("/api/engine/stop")
    btc = next(i for i in client.get("/api/instruments").json()["instruments"] if i["id"] == "CRY:BTCUSDT")
    assert all(x["in_use_by_v1_engine"] is False and x["data_now"]["has_data"] is False for x in btc["listings"])


def test_instruments_stored_in_db(client):
    rows = client.app.state.core.repo.list_instrument_rows()
    assert any(r["id"] == "FX:EURUSD" and r["asset_class"] == "FOREX" for r in rows)


def test_sessions_status(client):
    body = client.get("/api/sessions/status", params={"at": 1_797_408_000_000}).json()
    cal = {c["id"]: c for c in body["calendars"]}
    assert set(cal) == {"CRYPTO_24_7", "FX_24_5", "CME_GLOBEX", "US_EQUITY_RTH"}
    assert cal["FX_24_5"]["open"] is True and cal["US_EQUITY_RTH"]["open"] is False
    assert client.get("/api/sessions/status").status_code == 200


def test_fx_endpoints(client):
    rates = client.get("/api/fx/rates").json()
    assert rates["rates"] == [] and rates["official"] and "European Central Bank" in rates["attribution"]
    assert rates["service"]["auto_refresh"] is False and rates["service"]["day_boundary"] == "UTC"
    r = client.get("/api/fx/convert", params={"amount": 10, "from": "EUR", "to": "USD"})
    assert r.status_code == 404 and "No rate is fabricated" in r.json()["detail"]
    client.app.state.core.repo.upsert_fx_rates([FxRate("EUR", "USD", 1.0733, "2026-12-15", "ECB", True, 1)])
    ok = client.get("/api/fx/convert", params={"amount": 1000, "from": "USDT", "to": "EUR"}).json()
    assert ok["result"] == pytest.approx(1000 / 1.0733) and ok["informational"] is True
    assert any("1 USDT = 1 USD" in a for a in ok["assumptions"])
    assert client.get("/api/fx/convert", params={"amount": 1, "from": "E$R", "to": "USD"}).status_code == 422
    assert client.get("/api/fx/convert", params={"amount": -1, "from": "EUR", "to": "USD"}).status_code == 422


def test_account_stays_usdt_and_unchanged(client):
    acc = client.get("/api/paper/account").json()
    s = client.get("/api/settings").json()["settings"]
    assert s["simulation"]["account_currency"] == "USDT"
    s["simulation"]["account_currency"] = "EUR"
    assert client.put("/api/settings", json=s).status_code == 422
    assert client.get("/api/paper/account").json()["initial_balance"] == acc["initial_balance"]


def test_startup_never_waits_for_ecb(tmp_path, monkeypatch):
    monkeypatch.delenv("ORBITAL_FX_AUTOREFRESH", raising=False)

    class Hang:
        calls = 0

        async def fetch(self, timeout_s):
            Hang.calls += 1
            await asyncio.sleep(3600)

    app = create_app(db_path=str(tmp_path / "h.db"), autostart=False, market_factory=FakeMarket, fx_source=Hang())
    t0 = time.monotonic()
    with TestClient(app) as c:
        assert c.get("/api/health").json()["ok"]
        assert time.monotonic() - t0 < 5
    # attempts made while hanging were recorded as pending first (and count towards the limits)
    d = Database(tmp_path / "h.db")
    rows = Repository(d).fx_fetch_log()
    assert Hang.calls <= len(rows) <= 1 and all(r["outcome"] == "pending" for r in rows)
    d.close()


def test_startup_survives_failing_ecb(tmp_path, monkeypatch):
    monkeypatch.delenv("ORBITAL_FX_AUTOREFRESH", raising=False)

    class Boom:
        async def fetch(self, timeout_s):
            raise RuntimeError("ecb down")

    app = create_app(db_path=str(tmp_path / "b.db"), autostart=True, market_factory=FakeMarket, fx_source=Boom())
    with TestClient(app) as c:
        wait_running(c)
        assert c.get("/api/status").json()["state"] == "running"
        assert c.get("/api/fx/rates").status_code == 200
