"""Regression tests: every simulated fill is one all-or-nothing DB transaction, and a failed
write leaves both the database and the in-memory broker exactly as they were.

Also covers manual paper orders at broker level (validation before any state change) and the
"stale mark" flag for positions that have no market price since (re)load.
"""
import pytest

from app.config import SimulationSettings
from app.database.db import Database
from app.database.repository import Repository
from app.paper_trading.broker import OrderRejected, PaperBroker

SIM = SimulationSettings(initial_balance=10_000, fee_rate=0.001, slippage_bps=10, risk_per_trade_pct=1,
                         stop_atr_multiple=2, take_profit_atr_multiple=3, min_order_value=10)


class FailingRepo(Repository):
    """Repository that fails on a chosen write, to simulate a crash between statements."""

    def __init__(self, db, fail_on: str | None = None):
        super().__init__(db)
        self.fail_on = fail_on

    def insert_trade(self, f):
        if self.fail_on == "trade":
            raise RuntimeError("disk I/O error (simulated)")
        return super().insert_trade(f)

    def save_account(self, b, ts):
        if self.fail_on == "account":
            raise RuntimeError("disk I/O error (simulated)")
        return super().save_account(b, ts)


def counts(db: Database) -> tuple[int, int, float]:
    pos = db.query_one("SELECT COUNT(*) n FROM positions")["n"]
    trd = db.query_one("SELECT COUNT(*) n FROM trades")["n"]
    cash = db.query_one("SELECT cash FROM account WHERE id=1")["cash"]
    return pos, trd, cash


@pytest.mark.parametrize("fail_on", ["trade", "account"])
def test_failed_open_rolls_back_db_and_memory(tmp_path, fail_on):
    db = Database(tmp_path / "a.db")
    repo = FailingRepo(db)
    b = PaperBroker.new(SIM, repo, ts=1)
    before_db = counts(db)
    before_mem = (b.cash, b.fees_paid, dict(b.positions), len(b.fills))
    repo.fail_on = fail_on
    with pytest.raises(RuntimeError):
        b.open_position("BTC/USDT", "s", 100.0, 2, atr=1.0, max_value=10_000)
    assert counts(db) == before_db, "no partial position/trade/account rows may survive"
    assert (b.cash, b.fees_paid, dict(b.positions), len(b.fills)) == before_mem
    # the account is still usable afterwards
    repo.fail_on = None
    p = b.open_position("BTC/USDT", "s", 100.0, 3, atr=1.0, max_value=10_000)
    assert counts(db)[0:2] == (1, 1)
    assert db.query_one("SELECT cash FROM account")["cash"] == pytest.approx(b.cash)
    assert p.id in b.positions
    db.close()


@pytest.mark.parametrize("fail_on", ["trade", "account"])
def test_failed_close_rolls_back_db_and_memory(tmp_path, fail_on):
    db = Database(tmp_path / "c.db")
    repo = FailingRepo(db)
    b = PaperBroker.new(SIM, repo, ts=1)
    p = b.open_position("BTC/USDT", "s", 100.0, 2, atr=1.0, max_value=10_000)
    before_db = counts(db)
    before = (b.cash, b.fees_paid, b.realized_pnl, len(b.closed))
    repo.fail_on = fail_on
    with pytest.raises(RuntimeError):
        b.close_position(p.id, 105.0, 3, "exit signal")
    assert counts(db) == before_db
    row = db.query_one("SELECT status, exit_price FROM positions WHERE id=?", (p.id,))
    assert row == {"status": "open", "exit_price": None}
    assert (b.cash, b.fees_paid, b.realized_pnl, len(b.closed)) == before
    assert b.positions[p.id].status == "open" and b.positions[p.id].exit_price is None
    repo.fail_on = None
    closed = b.close_position(p.id, 105.0, 4, "exit signal")
    assert closed.status == "closed" and not b.positions
    assert db.query_one("SELECT cash FROM account")["cash"] == pytest.approx(b.cash)
    db.close()


def test_atomic_nested_savepoint_and_outer_rollback(tmp_path):
    db = Database(tmp_path / "n.db")
    with db.atomic():
        db.execute("INSERT INTO settings (key, value, updated_at) VALUES ('a', '1', 1)")
        with pytest.raises(ValueError):
            with db.atomic():
                db.execute("INSERT INTO settings (key, value, updated_at) VALUES ('b', '1', 1)")
                raise ValueError("inner")
    keys = {r["key"] for r in db.query("SELECT key FROM settings")}
    assert "a" in keys and "b" not in keys
    with pytest.raises(KeyError):
        with db.atomic():
            db.execute("INSERT INTO settings (key, value, updated_at) VALUES ('c', '1', 1)")
            raise KeyError("outer")
    assert db.query_one("SELECT key FROM settings WHERE key='c'") is None
    # executemany inside an open transaction no longer fails with "transaction within a transaction"
    with db.transaction():
        db.executemany("INSERT INTO settings (key, value, updated_at) VALUES (?, '1', 1)", [("d",), ("e",)])
    assert db.query_one("SELECT COUNT(*) n FROM settings WHERE key IN ('d','e')")["n"] == 2
    db.close()


def test_persisted_state_matches_memory_after_restart(tmp_path):
    path = tmp_path / "r.db"
    db = Database(path)
    b = PaperBroker.new(SIM, Repository(db), ts=1)
    p1 = b.open_position("A/USDT", "s", 100.0, 2, atr=1.0, max_value=10_000)
    b.open_position("B/USDT", "s", 50.0, 3, atr=0.5, max_value=10_000)
    b.close_position(p1.id, 110.0, 4, "exit signal")
    expected = (b.cash, b.realized_pnl, b.fees_paid)
    open_ids = sorted(b.positions)
    db.close()
    db2 = Database(path)
    b2 = PaperBroker(settings=SIM, store=Repository(db2))
    assert Repository(db2).load_broker(b2)
    assert (b2.cash, b2.realized_pnl, b2.fees_paid) == pytest.approx(expected)
    assert sorted(b2.positions) == open_ids
    # after a restart no market price has arrived yet: the position is flagged as stale
    assert all(p.to_dict()["price_stale"] for p in b2.positions.values())
    assert b2.account_dict()["stale_positions"] == 1
    b2.mark("B/USDT", 55.0, ts=10)
    assert not any(p.to_dict()["price_stale"] for p in b2.positions.values())
    assert b2.account_dict()["stale_positions"] == 0
    db2.close()


# ------------------------------------------------------------------ manual paper orders (broker level)
def test_manual_order_known_numbers():
    b = PaperBroker.new(SIM)
    p = b.open_manual_position("BTC/USDT", 100.0, 1, notional=1_000.0, max_value=5_000)
    fill = 100.0 * 1.001
    assert p.entry_price == pytest.approx(fill)
    assert p.qty == pytest.approx(1_000.0 / fill)
    assert p.entry_fee == pytest.approx(1.0)                   # 0.1 % of 1 000
    assert b.cash == pytest.approx(10_000 - 1_000 - 1.0)
    assert p.risk_amount == pytest.approx(1_000.0)             # no stop: whole value at risk
    assert p.strategy == "manual" and p.stop_price is None and p.take_profit is None
    closed = b.close_position(p.id, 110.0, 2, "manual close")
    exit_fill = 110.0 * 0.999
    value = p.qty * exit_fill
    assert closed.realized_pnl == pytest.approx(value - value * 0.001 - 1_001.0)
    assert b.cash == pytest.approx(10_000 + closed.realized_pnl)
    assert b.equity() == pytest.approx(b.initial_balance + b.realized_pnl)


@pytest.mark.parametrize("kwargs, match", [
    ({"notional": 5.0}, "below minimum"),
    ({"notional": -1.0}, "positive"),
    ({"notional": float("nan")}, "positive"),
    ({"notional": float("inf")}, "positive"),
    ({"notional": 2_000.0, "max_value": 1_000.0}, "risk allowance"),
    ({"notional": 9_995.0}, "insufficient simulated cash"),
    ({"notional": 100.0, "stop_price": 150.0}, "stop"),
    ({"notional": 100.0, "stop_price": 0.0}, "stop"),
    ({"notional": 100.0, "take_profit": 90.0}, "take-profit"),
    ({"notional": 100.0, "ref_price": 0.0}, "reference price"),
    ({"notional": 100.0, "ref_price": float("nan")}, "reference price"),
])
def test_manual_order_validation_changes_nothing(kwargs, match):
    b = PaperBroker.new(SIM)
    args = {"ref_price": 100.0, "max_value": 20_000.0, **kwargs}
    before = (b.cash, b.fees_paid, dict(b.positions), len(b.fills))
    with pytest.raises(OrderRejected, match=match):
        b.open_manual_position("BTC/USDT", args.pop("ref_price"), 1, **args)
    assert (b.cash, b.fees_paid, dict(b.positions), len(b.fills)) == before


def test_manual_order_one_per_symbol_and_close_unknown():
    b = PaperBroker.new(SIM)
    b.open_manual_position("BTC/USDT", 100.0, 1, notional=100.0, max_value=5_000)
    with pytest.raises(OrderRejected, match="already open"):
        b.open_manual_position("BTC/USDT", 100.0, 2, notional=100.0, max_value=5_000)
    with pytest.raises(OrderRejected, match="no open simulated position"):
        b.close_position(999, 100.0, 3, "manual close")
    with pytest.raises(OrderRejected, match="reference price"):
        b.close_position(next(iter(b.positions)), 0.0, 3, "manual close")


def test_concurrent_atomic_writers_from_threads(tmp_path):
    """Several threads writing through atomic()/execute at once: every unit commits, none interleaves."""
    import threading

    db = Database(tmp_path / "t.db")
    errors: list[BaseException] = []

    def worker(k: int) -> None:
        try:
            for i in range(50):
                with db.atomic():
                    db.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, '1', 1)", (f"{k}-{i}-a",))
                    db.execute("INSERT INTO settings (key, value, updated_at) VALUES (?, '1', 1)", (f"{k}-{i}-b",))
                db.executemany("INSERT INTO risk_events (ts, level, kind, message) VALUES (?, 'info', 'k', 'm')",
                               [(i,), (i,)])
        except BaseException as exc:   # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(k,)) for k in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors
    assert db.query_one("SELECT COUNT(*) n FROM settings WHERE key LIKE '%-a' OR key LIKE '%-b'")["n"] == 6 * 50 * 2
    assert db.query_one("SELECT COUNT(*) n FROM risk_events")["n"] == 6 * 50 * 2
    assert db.integrity_check() == "ok"
    db.close()
