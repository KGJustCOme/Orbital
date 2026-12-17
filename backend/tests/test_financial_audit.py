"""Phase E (second mission): financial / risk audit regressions.

Two defects found by the audit:
1. Each part of a partial sell is its own closed row, so selling ONE losing position in five pieces
   counted as five consecutive losses and could pause simulated trading automatically.
   The risk rules now merge the parts per position (``merge_partials``).
2. The periodic risk evaluation read only the newest 500 closed rows, while re-enabling a degraded
   strategy counted ALL rows: past 500 trades the acknowledgement could never clear, so a strategy
   that kept losing was never disabled again. The rules now always see the whole history.
"""
import pytest

from app.config import RiskSettings, SimulationSettings
from app.paper_trading.broker import PaperBroker, Position
from app.paper_trading.metrics import merge_partials, trade_stats
from app.risk.engine import RiskEngine

from .test_api_orders import buy
from .test_partial_sells import client, sell  # noqa: F401  (fixture re-export)

SIM = SimulationSettings(initial_balance=10_000, fee_rate=0.001, slippage_bps=0)


def row(i, pnl, root=None, strategy="s", t=None):
    return {"id": i, "root_id": root or i, "strategy": strategy, "realized_pnl": pnl, "entry_fee": 0.1,
            "exit_fee": 0.1, "exit_time": t if t is not None else i, "return_pct": None, "r_multiple": None}


def test_merge_partials_known_numbers():
    rows = [row(10, -1.0), row(11, -2.0, root=10, t=20), row(12, 4.0, root=10, t=30), row(13, -0.5)]
    m = merge_partials(rows)
    assert len(m) == 2
    pos10 = next(g for g in m if g["id"] == 10)
    assert pos10["realized_pnl"] == pytest.approx(1.0)        # -1 - 2 + 4
    assert pos10["parts"] == 3 and pos10["exit_time"] == 30
    assert pos10["entry_fee"] == pytest.approx(0.3) and pos10["exit_fee"] == pytest.approx(0.3)
    assert m[0]["id"] == 10                                    # newest exit first
    # totals are preserved: merging never creates or loses money
    assert sum(g["realized_pnl"] for g in m) == pytest.approx(sum(r["realized_pnl"] for r in rows))
    # rows without ids are not lumped together
    assert len(merge_partials([{"realized_pnl": -1, "exit_time": 1}, {"realized_pnl": -1, "exit_time": 2}])) == 2


def test_partial_parts_count_as_one_loss_for_the_streak_rule():
    b = PaperBroker.new(SIM)
    r = RiskEngine(RiskSettings(max_consecutive_losses=3))
    one_position_sold_in_five = [row(100 + k, -0.4, root=100, t=k) for k in range(5)]
    assert trade_stats(one_position_sold_in_five)["current_consecutive_losses"] == 5    # per-row view (UI)
    r.evaluate_portfolio(b, one_position_sold_in_five, 1)
    assert not r.trading_paused                                                          # ONE losing position
    three_positions = one_position_sold_in_five + [row(200, -1, t=10), row(300, -1, t=11)]
    r.evaluate_portfolio(b, three_positions, 2)
    assert r.trading_paused and r.auto_pause["value"] == 3


def test_degradation_ack_clears_past_500_trades():
    """The strategy re-enable acknowledgement must be compared with the same count the rule uses."""
    b = PaperBroker.new(SIM)
    rs = RiskSettings(degradation_min_trades=10, degradation_min_win_rate=40, max_consecutive_losses=100,
                      pause_on_limit=False)
    r = RiskEngine(rs)
    hist = [row(i, -1.0, strategy="bad", t=i) for i in range(1, 601)]
    r.evaluate_portfolio(b, hist, 1)
    assert "bad" in r.disabled_strategies
    assert r.enable_strategy(2, "bad", closed_trades=len(merge_partials(hist))) is not None
    r.evaluate_portfolio(b, hist, 3)
    assert "bad" not in r.disabled_strategies                   # acknowledged, no new trades
    r.evaluate_portfolio(b, hist + [row(601, -1.0, strategy="bad", t=601)], 4)
    assert "bad" in r.disabled_strategies                       # a new losing trade re-arms the rule


def test_engine_rules_use_the_whole_history_not_a_page(client):   # noqa: F811
    core = client.app.state.core
    t0 = core.broker.started_at
    for i in range(520):     # more than the old 500-row window, all winners except the newest few
        pnl = 1.0 if i < 515 else -1.0
        p = Position("BTC/USDT", "ma_crossover", 1.0, 100.0, t0 + i, 0.1, None, None, 10.0, status="closed",
                     exit_price=101.0, exit_time=t0 + 1000 + i, exit_fee=0.1, exit_reason="test",
                     realized_pnl=pnl, return_pct=pnl, r_multiple=0.1)
        p.id = core.repo.insert_position(p)
    seen = {}
    orig = core.risk.evaluate_portfolio

    def spy(broker, closed, ts, **kw):
        seen["n"] = len(closed)
        return orig(broker, closed, ts, **kw)
    core.risk.evaluate_portfolio = spy
    core._evaluate_portfolio_risk()
    assert seen["n"] == 520
    assert core.risk.auto_pause is not None and core.risk.auto_pause["kind"] == "loss_streak_limit"  # 5 newest lost


def core_streak_limit(c):
    return c.app.state.core.risk.settings.max_consecutive_losses


def test_partial_sells_of_one_losing_position_do_not_pause_the_engine(client):   # noqa: F811
    """End to end: buy, then sell the same position in five pieces at a (fee-only) loss."""
    pid = buy(client, 1_000.0).json()["position_id"]
    for _ in range(4):
        assert sell(client, pid, percent=25).json()["status"] == "filled"
    assert sell(client, pid).json()["status"] == "filled"        # the rest
    closed = client.get("/api/paper/closed").json()
    parts = [p for p in closed["positions"] if p["id"] == pid or p.get("partial_of") == pid]
    assert len(parts) == 5
    assert all(p["realized_pnl"] < 0 for p in parts)               # five losing rows...
    assert closed["stats"]["current_consecutive_losses"] == 5 and core_streak_limit(client) == 5
    core = client.app.state.core
    core._evaluate_portfolio_risk()
    merged = merge_partials(core.repo.closed_stats_rows(core.broker.started_at))
    assert len(merged) == 1
    assert merged[0]["realized_pnl"] == pytest.approx(sum(p["realized_pnl"] for p in parts))
    assert core.risk.auto_pause is None                          # 1 position, not 5 losses
    acc = client.get("/api/paper/account").json()
    assert acc["equity"] == pytest.approx(acc["initial_balance"] + acc["realized_pnl"] + acc["unrealized_pnl"], abs=1e-6)
    assert acc["realized_pnl"] == pytest.approx(closed["stats"]["total_pnl"], abs=1e-9)


def test_risk_history_cache_is_invalidated_by_new_closes(client):   # noqa: F811
    core = client.app.state.core
    calls = {"n": 0}
    orig = core.repo.closed_stats_rows

    def counting(*a, **kw):
        calls["n"] += 1
        return orig(*a, **kw)
    core.repo.closed_stats_rows = counting
    core._evaluate_portfolio_risk()
    core._evaluate_portfolio_risk()
    assert calls["n"] <= 1                       # unchanged history is read at most once
    pid = buy(client, 500.0).json()["position_id"]
    assert sell(client, pid, percent=50).json()["status"] == "filled"     # a new closed part
    before = calls["n"]
    core._evaluate_portfolio_risk()
    assert calls["n"] == before + 1 or len(core._closed_positions_for_risk()) == 1
    assert len(core._closed_positions_for_risk()) == 1 and core._closed_positions_for_risk()[0]["root_id"] == pid


def test_closed_history_page_uses_the_index_after_migration(tmp_path):
    from app.database.db import Database
    from .test_migration_v3 import make_v2_db
    p = tmp_path / "orbital.db"
    make_v2_db(p)
    db = Database(p)                       # v2 -> latest
    plan = db.query("EXPLAIN QUERY PLAN SELECT positions.*, s.parent_id AS partial_of FROM positions "
                    "LEFT JOIN position_splits s ON s.child_id = positions.id WHERE status='closed' AND "
                    "entry_time >= 0 ORDER BY exit_time DESC, positions.id DESC LIMIT 200")
    db.close()
    detail = " ".join(str(r.get("detail", r)) for r in plan)
    assert "idx_positions_status_exit" in detail and "TEMP B-TREE" not in detail.upper()
