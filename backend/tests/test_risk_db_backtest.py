import pytest

from app.backtest.engine import run_backtest, simulate
from app.config import RiskSettings, SimulationSettings
from app.database.db import MIGRATIONS, Database
from app.database.repository import Repository
from app.paper_trading.broker import PaperBroker
from app.risk.engine import RiskEngine
from app.strategies.base import STRATEGY_REGISTRY, Signal, load_strategies

from .conftest import make_candles

load_strategies()
SIM = SimulationSettings()
RISK = RiskSettings(max_drawdown_pct=10, max_consecutive_losses=3, max_total_exposure_pct=50,
                    max_position_pct=20, max_asset_exposure_pct=25, max_open_positions=2)


# ------------------------------------------------------------------ risk
def test_pre_trade_limits():
    b = PaperBroker.new(SIM)
    r = RiskEngine(RISK)
    d = r.pre_trade(b, "A/USDT", "s", atr_pct=1.0)
    assert d.allowed and d.max_value == pytest.approx(2_000)          # min(position 20%, asset 25%, total 50%)
    b.open_position("A/USDT", "s1", 100, 1, atr=0.01, max_value=2_000)
    d = r.pre_trade(b, "A/USDT", "s2", atr_pct=1.0)
    assert d.allowed and d.max_value == pytest.approx(500, rel=0.01)  # asset cap 2500 - 2000
    b.open_position("B/USDT", "s1", 100, 1, atr=0.01, max_value=2_000)
    d = r.pre_trade(b, "C/USDT", "s1", atr_pct=1.0)
    assert not d.allowed and "Open position limit" in d.reason
    assert not r.pre_trade(PaperBroker.new(SIM), "A/USDT", "s", atr_pct=50).allowed


def test_drawdown_pauses_and_resume_records_reason():
    b = PaperBroker.new(SIM)
    r = RiskEngine(RISK)
    b.cash = 8_500  # simulated 15% loss
    events = r.evaluate_portfolio(b, [], 1)
    assert r.trading_paused and "drawdown" in r.pause_reason
    assert any(e.kind == "drawdown_limit" and e.action == "pause_trading" for e in events)
    assert r.evaluate_portfolio(b, [], 2) == []          # no duplicate events
    assert not r.pre_trade(b, "A/USDT", "s", 1).allowed
    assert r.resume(3) == [] and r.trading_paused          # lifting the manual layer leaves the automatic pause
    evs = r.resume(3, scope="automatic")
    assert evs and not r.trading_paused and "drawdown" in evs[0].message


def test_consecutive_losses_and_degradation():
    b = PaperBroker.new(SIM)
    r = RiskEngine(RISK.model_copy(update={"degradation_min_trades": 3}))
    losses = [{"strategy": "bad", "realized_pnl": -1, "exit_time": i, "return_pct": -1} for i in range(3)]
    events = r.evaluate_portfolio(b, losses, 1)
    kinds = {e.kind for e in events}
    assert "loss_streak_limit" in kinds and "strategy_degradation" in kinds
    assert "bad" in r.disabled_strategies
    assert r.enable_strategy(2, "bad") is not None and "bad" not in r.disabled_strategies


def test_market_blocks_and_clears():
    r = RiskEngine(RISK)
    ev = r.evaluate_market("A/USDT", 1, bar_move_pct=9.0, atr_pct=1, data_age_s=2, stale_after_s=60)
    assert ev and "A/USDT" in r.blocked_symbols
    assert r.evaluate_market("A/USDT", 2, 9.0, 1, 2, 60) == []
    ev = r.evaluate_market("A/USDT", 3, 0.1, 1, 2, 60)
    assert ev[0].kind == "market_condition_cleared"
    r.evaluate_market("B/USDT", 4, 0.1, 1, None, 60)
    assert "stale" in r.blocked_symbols["B/USDT"]


# ------------------------------------------------------------------ database
def test_migrations_idempotent(tmp_path):
    p = tmp_path / "m.db"
    d = Database(p)
    assert d.schema_version() == len(MIGRATIONS)
    d.close()
    d = Database(p)
    assert d.migrate() == len(MIGRATIONS)
    assert d.integrity_check() == "ok"
    d.close()


def test_candle_upsert_no_duplicates_and_forming_skipped(db):
    repo = Repository(db)
    cs = make_candles(50)
    repo.upsert_candles(cs)
    repo.upsert_candles(cs[-10:])
    cs[-1].closed = False
    assert db.query_one("SELECT COUNT(*) n FROM candles")["n"] == 50
    got = repo.get_candles("TEST/USDT", "5m", 20)
    assert len(got) == 20 and got[-1].open_time == cs[-1].open_time and got[0].open_time < got[-1].open_time


def test_signal_dedup(db):
    repo = Repository(db)
    s = Signal("A/USDT", "5m", "x", 123, 100, 1.0, "test-fixture", "BUY", 60, [], {"rsi": 50}, "e", [])
    assert repo.insert_signal(s) is not None
    assert repo.insert_signal(s) is None
    [row] = repo.list_signals()
    assert row["indicators"] == {"rsi": 50}


def test_settings_roundtrip(db):
    repo = Repository(db)
    s = repo.load_settings()
    s.market.symbols = ["btc/usdt", "ETH/USDT"]
    from app.config import Settings
    s = Settings.model_validate(s.model_dump())
    repo.save_settings(s)
    assert repo.load_settings().market.symbols == ["BTC/USDT", "ETH/USDT"]


# ------------------------------------------------------------------ backtest
def test_backtest_does_not_use_future_information():
    """Changing bars after time k must not change any trade decided before k."""
    cs = make_candles(700, seed=21, tf="1h")
    strat = STRATEGY_REGISTRY["rsi_momentum"]()
    base = simulate(cs, strat, SIM, RISK, trade_from=210)
    k = 500
    altered = [c for c in cs[:k]]
    for c in cs[k:]:
        from dataclasses import replace
        altered.append(replace(c, open=c.open * 3, high=c.high * 3, low=c.low * 3, close=c.close * 3))
    alt = simulate(altered, strat, SIM, RISK, trade_from=210)
    cutoff = cs[k].open_time
    before_a = [(t["entry_time"], round(t["entry_price"], 8)) for t in base["trades"] if t["entry_time"] < cutoff]
    before_b = [(t["entry_time"], round(t["entry_price"], 8)) for t in alt["trades"] if t["entry_time"] < cutoff]
    assert before_a and before_a == before_b


def test_backtest_fills_at_next_bar_open():
    cs = make_candles(600, seed=4, tf="1h")
    res = simulate(cs, STRATEGY_REGISTRY["macd_trend"](), SIM, RISK, trade_from=210)
    opens = {c.open_time: c.open for c in cs}
    assert res["trades"]
    for t in res["trades"]:
        assert t["entry_time"] in opens
        assert t["entry_price"] == pytest.approx(opens[t["entry_time"]] * (1 + SIM.slippage_bps / 10_000))
        assert t["signal_id"] < cs.index(next(c for c in cs if c.open_time == t["entry_time"]))


def test_run_backtest_in_and_out_of_sample():
    cs = make_candles(900, seed=8, tf="1h")
    r = run_backtest(cs, STRATEGY_REGISTRY["multi_confirmation"](), SIM, RISK, oos_fraction=0.3)
    assert r["in_sample"]["end"] < r["out_of_sample"]["start"] + 1
    assert r["split_time"] == r["out_of_sample"]["start"]
    for seg in ("in_sample", "out_of_sample"):
        assert r[seg]["equity_curve"] and r[seg]["fees_paid"] >= 0
    with pytest.raises(ValueError):
        run_backtest(cs[:200], STRATEGY_REGISTRY["bollinger"](), SIM, RISK)
