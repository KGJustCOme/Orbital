"""Indicator frame + market-condition analysis built from a candle series."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence

from ..market_data.models import Candle
from . import technical as ta

MIN_BARS = 60


@dataclass
class IndicatorFrame:
    """All indicator series for one symbol/timeframe, aligned with ``candles``."""

    candles: list[Candle]
    close: list[float]
    high: list[float]
    low: list[float]
    volume: list[float]
    series: dict[str, ta.Series]
    sr: dict[str, Any]

    @property
    def size(self) -> int:
        return len(self.close)

    def v(self, name: str, back: int = 0) -> float | None:
        s = self.series.get(name)
        if not s or len(s) <= back:
            return None
        return s[-1 - back]


def build_frame(candles: Sequence[Candle], params: dict | None = None) -> IndicatorFrame:
    p = {"sma_fast": 20, "sma_slow": 50, "ema_fast": 9, "ema_mid": 21, "ema_slow": 50, "ema_trend": 200,
         "rsi": 14, "macd_fast": 12, "macd_slow": 26, "macd_signal": 9, "bb": 20, "bb_mult": 2.0,
         "atr": 14, "roc": 10, "vol": 20, "volume": 20, "adx": 14}
    if params:
        p.update(params)
    cs = list(candles)
    close = [c.close for c in cs]
    high = [c.high for c in cs]
    low = [c.low for c in cs]
    volume = [c.volume for c in cs]
    m_line, m_sig, m_hist = ta.macd(close, int(p["macd_fast"]), int(p["macd_slow"]), int(p["macd_signal"]))
    bb = ta.bollinger(close, int(p["bb"]), float(p["bb_mult"]))
    adx = ta.adx(high, low, close, int(p["adx"]))
    atr = ta.atr(high, low, close, int(p["atr"]))
    series: dict[str, ta.Series] = {
        "sma_fast": ta.sma(close, int(p["sma_fast"])),
        "sma_slow": ta.sma(close, int(p["sma_slow"])),
        "ema_fast": ta.ema(close, int(p["ema_fast"])),
        "ema_mid": ta.ema(close, int(p["ema_mid"])),
        "ema_slow": ta.ema(close, int(p["ema_slow"])),
        "ema_trend": ta.ema(close, int(p["ema_trend"])),
        "rsi": ta.rsi(close, int(p["rsi"])),
        "macd": m_line, "macd_signal": m_sig, "macd_hist": m_hist,
        "bb_upper": bb["upper"], "bb_middle": bb["middle"], "bb_lower": bb["lower"],
        "bb_bandwidth": bb["bandwidth"], "bb_percent_b": bb["percent_b"],
        "atr": atr,
        "atr_pct": [a / c * 100 if a is not None and c else None for a, c in zip(atr, close)],
        "roc": ta.roc(close, int(p["roc"])),
        "volatility": ta.volatility(close, int(p["vol"])),
        "volume_ratio": ta.volume_ratio(volume, int(p["volume"])),
        "adx": adx["adx"], "plus_di": adx["plus_di"], "minus_di": adx["minus_di"],
    }
    sr = ta.support_resistance(high, low, close)
    return IndicatorFrame(cs, close, high, low, volume, series, sr)


def classify_trend(f: IndicatorFrame) -> dict[str, Any]:
    """Rule-based trend classification with the evidence used."""
    price = f.close[-1] if f.close else None
    ema_mid, ema_slow, ema_trend = f.v("ema_mid"), f.v("ema_slow"), f.v("ema_trend")
    adx, pdi, mdi = f.v("adx"), f.v("plus_di"), f.v("minus_di")
    slope = None
    if f.size > 10 and f.v("ema_slow") is not None and f.v("ema_slow", 10) is not None:
        slope = (f.v("ema_slow") / f.v("ema_slow", 10) - 1) * 100
    if price is None or ema_mid is None or ema_slow is None:
        return {"state": "UNKNOWN", "strength": None, "slope_pct": slope, "reason": "insufficient history"}
    score = 0
    score += 1 if price > ema_mid else -1
    score += 1 if ema_mid > ema_slow else -1
    if ema_trend is not None:
        score += 1 if price > ema_trend else -1
    if slope is not None:
        score += 1 if slope > 0.05 else (-1 if slope < -0.05 else 0)
    if pdi is not None and mdi is not None:
        score += 1 if pdi > mdi else -1
    trending = adx is not None and adx >= 20
    if score >= 3 and trending:
        state = "UPTREND"
    elif score <= -3 and trending:
        state = "DOWNTREND"
    elif score >= 3:
        state = "WEAK_UPTREND"
    elif score <= -3:
        state = "WEAK_DOWNTREND"
    else:
        state = "RANGE"
    return {"state": state, "strength": adx, "slope_pct": slope, "score": score,
            "reason": f"trend score {score:+d} of 5, ADX {adx:.1f}" if adx is not None else f"trend score {score:+d}"}


def snapshot(f: IndicatorFrame) -> dict[str, Any]:
    """JSON-safe summary of the latest indicator values."""
    keys = ["sma_fast", "sma_slow", "ema_fast", "ema_mid", "ema_slow", "ema_trend", "rsi", "macd",
            "macd_signal", "macd_hist", "bb_upper", "bb_middle", "bb_lower", "bb_bandwidth", "bb_percent_b",
            "atr", "atr_pct", "roc", "volatility", "volume_ratio", "adx", "plus_di", "minus_di"]
    out: dict[str, Any] = {k: clean(f.v(k)) for k in keys}
    out["price"] = f.close[-1] if f.close else None
    out["trend"] = classify_trend(f)
    out["support"] = clean(f.sr.get("nearest_support"))
    out["resistance"] = clean(f.sr.get("nearest_resistance"))
    out["levels"] = {"supports": f.sr.get("supports", []), "resistances": f.sr.get("resistances", [])}
    if f.candles:
        out["bar_time"] = f.candles[-1].open_time
        out["source"] = f.candles[-1].source
    return out


def clean(x: float | None, digits: int = 8) -> float | None:
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return None
    return round(float(x), digits)
