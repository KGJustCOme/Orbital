import pytest

from app.backtest.engine import prefix_frame
from app.indicators.analysis import build_frame
from app.strategies.base import STRATEGY_REGISTRY, SignalType, Strategy, load_strategies, register, score_conditions

from .conftest import make_candles

load_strategies()
EXPECTED = {"ma_crossover", "rsi_momentum", "macd_trend", "bollinger", "multi_confirmation"}


def test_registry_contains_initial_strategies():
    assert EXPECTED <= set(STRATEGY_REGISTRY)


@pytest.mark.parametrize("sid", sorted(EXPECTED))
def test_structured_output(sid):
    cs = make_candles(400, seed=11)
    strat = STRATEGY_REGISTRY[sid]()
    seen = set()
    for j in range(250, 400):
        sig = strat.run(build_frame(cs[: j + 1]), "TEST/USDT", "5m")
        assert sig is not None
        assert sig.symbol == "TEST/USDT" and sig.strategy == sid and sig.source == "test-fixture"
        assert sig.ts == cs[j].close_time and sig.price == cs[j].close
        assert sig.classification in SignalType.__members__
        assert 0 <= sig.score <= 100
        assert isinstance(sig.explanation, str) and sig.explanation
        assert isinstance(sig.indicators, dict) and isinstance(sig.risk_notes, list)
        if sig.direction != 0:
            assert sig.conditions and all({"name", "met", "weight"} <= set(c) for c in sig.conditions)
        seen.add(sig.classification)
    assert len(seen) >= 2, f"{sid} never produced a non-neutral signal on 150 bars"


def test_insufficient_history_returns_none():
    strat = STRATEGY_REGISTRY["ma_crossover"]()
    assert strat.run(build_frame(make_candles(30)), "T/USDT", "5m") is None


@pytest.mark.parametrize("sid", sorted(EXPECTED))
def test_no_lookahead_prefix_equivalence(sid):
    """Signals from a frame sliced out of the full history equal signals from data truncated at that bar."""
    cs = make_candles(380, seed=5)
    full = build_frame(cs)
    strat = STRATEGY_REGISTRY[sid]()
    for j in (220, 260, 300, 379):
        a = strat.run(prefix_frame(full, j), "T/USDT", "5m")
        b = strat.run(build_frame(cs[: j + 1]), "T/USDT", "5m")
        assert (a.classification, a.score, a.explanation) == (b.classification, b.score, b.explanation)


def test_crossover_detected_on_crafted_series():
    # long decline then sharp rally => EMA9 crosses above EMA21 exactly once in the rally
    from app.market_data.models import Candle
    closes = [100 - i * 0.2 for i in range(220)] + [56 + i * 1.5 for i in range(15)]
    cs = [Candle("T/USDT", "5m", i * 300_000, (i + 1) * 300_000 - 1, c, c * 1.002, c * 0.998, c, 10, 10 * c,
                 "test-fixture") for i, c in enumerate(closes)]
    strat = STRATEGY_REGISTRY["ma_crossover"]()
    sigs = [strat.run(build_frame(cs[: j + 1]), "T/USDT", "5m") for j in range(220, len(cs))]
    buys = [s for s in sigs if s.direction > 0]
    assert len(buys) == 1
    assert buys[0].conditions[0]["name"] == "EMA crossover"


def test_score_conditions_weighting():
    conds = [{"met": True, "weight": 3}, {"met": False, "weight": 1}]
    assert score_conditions(conds) == 75.0
    assert score_conditions([]) == 0.0


def test_custom_strategy_plugs_in_without_core_changes():
    from app.strategies.base import Evaluation

    @register
    class AlwaysNeutral(Strategy):
        id = "test_always_neutral"
        name = "Test"
        default_params = {"x": 1}

        def evaluate(self, f):
            return Evaluation(SignalType.NEUTRAL, 0.0, [], {"x": self.params["x"]}, "test")

    try:
        s = STRATEGY_REGISTRY["test_always_neutral"]({"x": "5", "unknown": 3})
        assert s.params == {"x": 5}
        assert s.run(build_frame(make_candles(100)), "T/USDT", "5m").classification == "NEUTRAL"
    finally:
        STRATEGY_REGISTRY.pop("test_always_neutral")
