"""Phase B (second mission): the manual pause and the automatic (rule) pause are two independent,
persistent layers. Restarts never re-enable simulated trading; only explicit user actions do."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.database.db import LATEST_SCHEMA, MIGRATIONS, V4_NEW_TABLES, Database
from app.main import create_app
from app.paper_trading.broker import Position

from .conftest import FakeMarket
from .test_api_orders import buy, wait_running
from .test_migration_v2 import fp_file
from .test_migration_v3 import make_v2_db


def open_app(path, **kw):
    app = create_app(db_path=str(path), autostart=True, market_factory=FakeMarket)
    return TestClient(app, **kw)


def add_losses(core, n: int) -> None:
    """Insert ``n`` closed losing positions of the current account and run the portfolio rules."""
    t0 = core.broker.started_at
    for i in range(n):
        p = Position("BTC/USDT", "ma_crossover", 1.0, 100.0, t0 + i, 0.1, None, None, 10.0, status="closed",
                     exit_price=99.0, exit_time=t0 + 1000 + i, exit_fee=0.1, exit_reason="stop-loss",
                     realized_pnl=-1.2, return_pct=-1.2, r_multiple=-0.12)
        p.id = core.repo.insert_position(p)
    core._evaluate_portfolio_risk()


def risk(c):
    return c.get("/api/risk").json()


def test_manual_pause_survives_restart_and_app_reopen(tmp_path):
    db = tmp_path / "r.db"
    with open_app(db) as c:
        wait_running(c)
        r = c.post("/api/risk/pause", json={"reason": "holiday"}).json()
        assert r["changed"] and r["manual_pause"]["reason"] == "holiday" and r["automatic_pause"] is None
        at = r["manual_pause"]["at"]
        assert c.post("/api/engine/restart").status_code == 200        # service restart inside the app
        wait_running(c)
        assert risk(c)["manual_pause"] == {"reason": "holiday", "at": at}
    with open_app(db) as c:                                              # close + reopen the application
        wait_running(c)
        st = risk(c)
        assert st["trading_paused"] and st["manual_pause"] == {"reason": "holiday", "at": at}
        assert c.get("/api/status").json()["risk"]["manual_pause"]["reason"] == "holiday"
        r = buy(c, 100.0)
        assert r.status_code == 409 and "paused manually: holiday" in r.json()["detail"]


def test_automatic_pause_persists_and_is_independent_of_manual(tmp_path):
    db = tmp_path / "r.db"
    with open_app(db) as c:
        wait_running(c)
        core = c.app.state.core
        add_losses(core, core.settings.risk.max_consecutive_losses)
        st = risk(c)
        assert st["automatic_pause"]["kind"] == "loss_streak_limit" and st["manual_pause"] is None
        auto_at = st["automatic_pause"]["at"]
        c.post("/api/risk/pause", json={"reason": "also manual"})
    with open_app(db) as c:
        wait_running(c)
        st = risk(c)
        # restored from the database, not recomputed: same timestamp
        assert st["automatic_pause"]["at"] == auto_at and st["manual_pause"]["reason"] == "also manual"
        # lifting the manual pause leaves the automatic block in place
        r = c.post("/api/risk/resume", json={"scope": "manual"}).json()
        assert r["changed"] and r["manual_pause"] is None and r["automatic_pause"] is not None
        assert r["trading_paused"] and buy(c, 100.0).status_code == 409
        # acknowledging the automatic pause leaves no pause at all and trading works
        r = c.post("/api/risk/resume", json={"scope": "automatic"}).json()
        assert r["changed"] and not r["trading_paused"] and r["acknowledgements"]["loss_streak"] == 5
        core = c.app.state.core
        core._evaluate_portfolio_risk()                 # same, unchanged streak: does NOT re-pause
        assert not risk(c)["trading_paused"]
        assert buy(c, 100.0).status_code == 201
    with open_app(db) as c:                              # the acknowledgement survives a restart too
        wait_running(c)
        c.app.state.core._evaluate_portfolio_risk()
        assert not risk(c)["trading_paused"]
        add_losses(c.app.state.core, 1)                   # a NEW loss: the rule re-arms
        st = risk(c)
        assert st["automatic_pause"]["kind"] == "loss_streak_limit" and st["automatic_pause"]["value"] == 6


def test_manual_resume_never_lifts_automatic_and_vice_versa(tmp_path):
    with open_app(tmp_path / "r.db") as c:
        wait_running(c)
        c.post("/api/risk/pause", json={"reason": "manual"})
        add_losses(c.app.state.core, 5)
        r = c.post("/api/risk/resume", json={"scope": "automatic"}).json()
        assert r["manual_pause"]["reason"] == "manual" and r["automatic_pause"] is None and r["trading_paused"]
        r = c.post("/api/risk/resume").json()             # default scope: manual
        assert not r["trading_paused"]
        assert c.post("/api/risk/resume", json={"scope": "everything"}).status_code == 422


def test_db_error_never_confirms_a_risk_change(tmp_path, monkeypatch):
    with open_app(tmp_path / "r.db", raise_server_exceptions=False) as c:
        wait_running(c)
        core = c.app.state.core

        def boom(*a, **k):
            raise sqlite3.OperationalError("disk I/O error (simulated)")
        n_events = len(risk(c)["events"])
        monkeypatch.setattr(core.repo, "save_risk_state", boom)
        r = c.post("/api/risk/pause", json={"reason": "x"})
        assert r.status_code == 500 and "error_id" in r.json()
        assert not risk(c)["trading_paused"] and len(risk(c)["events"]) == n_events   # nothing half-applied
        monkeypatch.undo()
        assert c.post("/api/risk/pause", json={"reason": "x"}).json()["changed"]
        monkeypatch.setattr(core.repo, "save_risk_state", boom)
        assert c.post("/api/risk/resume").status_code == 500
        assert risk(c)["manual_pause"]["reason"] == "x"                             # still paused
        monkeypatch.undo()
        assert core.repo.load_risk_state()["manual_pause"]["reason"] == "x"          # memory == database


def test_automatic_pause_fails_closed_when_it_cannot_be_saved(tmp_path, monkeypatch):
    with open_app(tmp_path / "r.db") as c:
        wait_running(c)
        core = c.app.state.core
        real = core.repo.save_risk_state
        monkeypatch.setattr(core.repo, "save_risk_state",
                            lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("locked")))
        add_losses(core, 5)
        assert risk(c)["trading_paused"]                   # paused in memory even though not saved
        monkeypatch.setattr(core.repo, "save_risk_state", real)
        core._evaluate_portfolio_risk()                    # retried on the next evaluation
        assert core.repo.load_risk_state()["auto_pause"]["kind"] == "loss_streak_limit"


def test_repeated_requests_are_idempotent_and_audited(tmp_path):
    with open_app(tmp_path / "r.db") as c:
        wait_running(c)
        assert c.post("/api/risk/pause", json={"reason": "a"}).json()["changed"] is True
        again = c.post("/api/risk/pause", json={"reason": "b"}).json()
        assert again["changed"] is False and again["manual_pause"]["reason"] == "a"   # no toggle, no overwrite
        assert c.post("/api/risk/resume").json()["changed"] is True
        assert c.post("/api/risk/resume").json()["changed"] is False
        assert c.post("/api/risk/resume", json={"scope": "automatic"}).json()["changed"] is False
        ev = [e for e in risk(c)["events"] if e["kind"] in ("manual_pause", "resume")]
        assert [e["kind"] for e in ev] == ["resume", "manual_pause"]                  # newest first, one each
        assert ev[0]["details"]["layer"] == "manual" and ev[1]["details"]["layer"] == "manual"
        assert ev[0]["ts"] >= ev[1]["ts"]
        assert c.post("/api/risk/pause", json={"reason": ""}).status_code == 422


def test_reset_keeps_manual_pause_and_clears_automatic(tmp_path):
    with open_app(tmp_path / "r.db") as c:
        wait_running(c)
        add_losses(c.app.state.core, 5)
        c.post("/api/risk/pause", json={"reason": "keep me"})
        c.post("/api/paper/reset", json={"confirm": True})
        st = risk(c)
        assert st["manual_pause"]["reason"] == "keep me" and st["automatic_pause"] is None
        assert c.app.state.core.repo.load_risk_state()["auto_pause"] is None


def test_strategy_reenable_is_remembered(tmp_path):
    with open_app(tmp_path / "r.db") as c:
        wait_running(c)
        core = c.app.state.core
        core.settings.risk.degradation_min_trades = 5
        add_losses(core, 6)
        assert "ma_crossover" in risk(c)["disabled_strategies"]
        assert c.post("/api/strategies/ma_crossover/enable-trading").status_code == 200
        core._evaluate_portfolio_risk()
        assert "ma_crossover" not in risk(c)["disabled_strategies"]      # not re-disabled for the same trades
        add_losses(core, 1)
        assert "ma_crossover" in risk(c)["disabled_strategies"]          # new losing trade: rule re-arms


def test_v3_copy_migrates_to_v4_without_touching_data(tmp_path):
    p = tmp_path / "orbital.db"
    make_v2_db(p)
    c = sqlite3.connect(p)
    c.executescript(MIGRATIONS[2])
    c.execute("PRAGMA user_version=3")
    c.execute("INSERT INTO paper_orders (client_order_id, created_at, symbol, side, status, reason, request) "
              "VALUES ('legacy-order-1', 1, 'BTC/USDT', 'BUY', 'rejected', 'old', '{}')")
    c.commit()
    c.close()
    before = fp_file(p)
    db = Database(p)
    assert db.schema_version() == LATEST_SCHEMA and db.last_backup is not None
    db.close()
    after = fp_file(p)
    assert all(after[t] == fp for t, fp in before.items())
    assert set(after) - set(before) == set(V4_NEW_TABLES)
    with open_app(p) as cl:            # an old database starts unpaused (no risk_state row yet)
        wait_running(cl)
        assert risk(cl)["trading_paused"] is False


@pytest.mark.parametrize("scope", ["manual", "automatic"])
def test_resume_without_any_pause_is_a_noop(tmp_path, scope):
    with open_app(tmp_path / "r.db") as c:
        wait_running(c)
        r = c.post("/api/risk/resume", json={"scope": scope}).json()
        assert r["changed"] is False and r["trading_paused"] is False
