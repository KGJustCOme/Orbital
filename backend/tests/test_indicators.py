import math

import pytest

from app.indicators import technical as ta
from app.indicators.analysis import build_frame, classify_trend, snapshot

from .conftest import make_candles

# StockCharts' published RSI(14) worked example
RSI_CLOSES = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28,
              46.28, 46.00, 46.03, 46.41, 46.22, 45.64]
RSI_EXPECTED = {14: 70.53, 15: 66.32, 16: 66.55, 17: 69.41, 18: 66.36, 19: 57.97}


def test_sma_and_ema_reference_values():
    assert ta.sma([1, 2, 3, 4, 5], 3) == [None, None, 2, 3, 4]
    assert ta.ema([1, 2, 3, 4, 5], 3) == [None, None, 2, 3, 4]
    e = ta.ema([10, 11, 12, 13, 20], 2)        # k = 2/3, seed 10.5
    assert e[1] == pytest.approx(10.5)
    assert e[2] == pytest.approx(12 * 2 / 3 + 10.5 / 3)


def test_rsi_matches_published_example():
    r = ta.rsi(RSI_CLOSES, 14)
    assert all(v is None for v in r[:14])
    # exact first value: avg gain 3.34/14, avg loss 1.40/14 -> RS 2.385714
    assert r[14] == pytest.approx(100 - 100 / (1 + (3.34 / 14) / (1.40 / 14)), abs=1e-9)
    # the published table rounds intermediate averages, hence the small tolerance
    for i, expected in RSI_EXPECTED.items():
        assert r[i] == pytest.approx(expected, abs=0.1)


def test_rsi_extremes():
    assert ta.rsi(list(range(1, 40)), 14)[-1] == 100.0
    assert ta.rsi([5.0] * 30, 14)[-1] == 50.0
    assert ta.rsi(list(range(40, 1, -1)), 14)[-1] == pytest.approx(0.0)


def test_macd_is_difference_of_emas():
    closes = [c.close for c in make_candles(120)]
    line, sig, hist = ta.macd(closes)
    e12, e26 = ta.ema(closes, 12), ta.ema(closes, 26)
    assert line[25] == pytest.approx(e12[25] - e26[25])
    assert line[24] is None
    first_sig = next(i for i, v in enumerate(sig) if v is not None)
    assert first_sig == 25 + 8
    assert hist[-1] == pytest.approx(line[-1] - sig[-1])
    with pytest.raises(ValueError):
        ta.macd(closes, 26, 12)


def test_bollinger_constant_and_known_window():
    bb = ta.bollinger([10.0] * 25, 20, 2)
    assert bb["upper"][-1] == bb["lower"][-1] == bb["middle"][-1] == 10.0
    assert bb["percent_b"][-1] == 0.5
    bb = ta.bollinger([1, 2, 3, 4, 5], 5, 2)
    sd = math.sqrt(2.0)  # population std of 1..5
    assert bb["middle"][-1] == 3
    assert bb["upper"][-1] == pytest.approx(3 + 2 * sd)


def test_atr_true_range_and_wilder():
    high, low, close = [11, 12, 13, 14], [9, 10, 11, 12], [10, 11, 12, 13]
    assert ta.true_range(high, low, close) == [2, 2, 2, 2]
    assert ta.atr(high, low, close, 3)[-1] == pytest.approx(2.0)
    # gap: true range uses previous close
    assert ta.true_range([10, 20], [9, 19], [9.5, 19.5])[1] == pytest.approx(20 - 9.5)


def test_roc_volatility_volume_ratio():
    assert ta.roc([100, 110, 121], 1)[1:] == [pytest.approx(10.0), pytest.approx(10.0)]
    assert ta.volatility([100.0] * 30, 20)[-1] == 0.0
    assert ta.volume_ratio([10] * 20 + [30], 20)[-1] == pytest.approx(3.0)


def test_adx_strong_trend_and_direction():
    n = 80
    high = [100 + i * 1.0 + 0.5 for i in range(n)]
    low = [100 + i * 1.0 - 0.5 for i in range(n)]
    close = [100 + i * 1.0 for i in range(n)]
    out = ta.adx(high, low, close, 14)
    assert out["adx"][-1] > 50
    assert out["plus_di"][-1] > out["minus_di"][-1]


def test_support_resistance_brackets_price(candles):
    f = build_frame(candles)
    sr = f.sr
    price = f.close[-1]
    assert sr["nearest_support"] is None or sr["nearest_support"] < price
    assert sr["nearest_resistance"] is None or sr["nearest_resistance"] > price


def test_invalid_period():
    with pytest.raises(ValueError):
        ta.sma([1, 2, 3], 0)


def test_all_frame_series_are_causal(candles):
    """Value at index i must be identical whether or not later bars exist (no look-ahead)."""
    full = build_frame(candles)
    for cut in (80, 150, 260, 399):
        part = build_frame(candles[:cut])
        for name, series in part.series.items():
            for i in range(cut):
                a, b = series[i], full.series[name][i]
                if a is None or b is None:
                    assert a == b, (name, i)
                else:
                    assert a == pytest.approx(b, rel=1e-9, abs=1e-12), (name, i)


def test_snapshot_json_safe_and_trend(candles):
    f = build_frame(candles)
    snap = snapshot(f)
    assert snap["price"] == candles[-1].close
    assert snap["source"] == "test-fixture"
    assert snap["trend"]["state"] in {"UPTREND", "DOWNTREND", "WEAK_UPTREND", "WEAK_DOWNTREND", "RANGE"}
    for k, v in snap.items():
        if isinstance(v, float):
            assert math.isfinite(v)
    up = build_frame(make_candles(300, drift=0.004, vol=0.002))
    assert classify_trend(up)["state"] in ("UPTREND", "WEAK_UPTREND")
