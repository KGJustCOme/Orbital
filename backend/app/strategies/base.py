"""Strategy framework.

A strategy is a class deriving from :class:`Strategy`, decorated with
:func:`register`. Any module placed in ``app/strategies/`` is discovered
automatically by :func:`load_strategies`, so new strategies need no core changes.

The ``score`` produced by a strategy is an *evidence score* (0-100): the weighted
share of the strategy's conditions that support the classification. It is NOT a
probability of profit and is not statistically calibrated.
"""
from __future__ import annotations

import importlib
import pkgutil
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, ClassVar

from ..indicators.analysis import IndicatorFrame, classify_trend, clean


class SignalType(str, Enum):
    STRONG_BUY = "STRONG_BUY"
    BUY = "BUY"
    NEUTRAL = "NEUTRAL"
    SELL = "SELL"
    STRONG_SELL = "STRONG_SELL"

    @property
    def direction(self) -> int:
        return {"STRONG_BUY": 1, "BUY": 1, "NEUTRAL": 0, "SELL": -1, "STRONG_SELL": -1}[self.value]


@dataclass
class Evaluation:
    classification: SignalType
    score: float
    conditions: list[dict[str, Any]]
    indicators: dict[str, Any]
    explanation: str


@dataclass
class Signal:
    symbol: str
    timeframe: str
    strategy: str
    ts: int                 # close time of the bar that produced the signal (epoch ms)
    bar_time: int           # open time of that bar
    price: float            # close of that bar
    source: str             # market data provider
    classification: str
    score: float
    conditions: list[dict[str, Any]]
    indicators: dict[str, Any]
    explanation: str
    risk_notes: list[str] = field(default_factory=list)
    id: int | None = None
    status: str = "new"
    status_reason: str | None = None

    @property
    def direction(self) -> int:
        return SignalType(self.classification).direction

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def cond(name: str, met: bool, weight: float = 1.0, detail: str = "") -> dict[str, Any]:
    return {"name": name, "met": bool(met), "weight": weight, "detail": detail}


def score_conditions(conds: list[dict[str, Any]]) -> float:
    total = sum(c["weight"] for c in conds)
    if total <= 0:
        return 0.0
    return round(100.0 * sum(c["weight"] for c in conds if c["met"]) / total, 1)


class Strategy(ABC):
    id: ClassVar[str] = "base"
    name: ClassVar[str] = "Base"
    description: ClassVar[str] = ""
    default_params: ClassVar[dict[str, Any]] = {}
    min_bars: ClassVar[int] = 60

    def __init__(self, params: dict[str, Any] | None = None):
        merged = dict(self.default_params)
        for k, v in (params or {}).items():
            if k in merged:
                merged[k] = type(merged[k])(v) if not isinstance(merged[k], bool) else bool(v)
        self.params = merged

    @abstractmethod
    def evaluate(self, f: IndicatorFrame) -> Evaluation:
        """Inspect the latest *closed* bar of the frame. Must not read beyond index -1."""

    def run(self, f: IndicatorFrame, symbol: str, timeframe: str) -> Signal | None:
        if f.size < self.min_bars:
            return None
        ev = self.evaluate(f)
        last = f.candles[-1]
        return Signal(
            symbol=symbol, timeframe=timeframe, strategy=self.id, ts=last.close_time, bar_time=last.open_time,
            price=last.close, source=last.source, classification=ev.classification.value,
            score=ev.score, conditions=ev.conditions,
            indicators={k: clean(v) if isinstance(v, float) else v for k, v in ev.indicators.items()},
            explanation=ev.explanation, risk_notes=risk_observations(f, ev.classification))

    @classmethod
    def describe(cls) -> dict[str, Any]:
        return {"id": cls.id, "name": cls.name, "description": cls.description,
                "default_params": dict(cls.default_params), "min_bars": cls.min_bars}


def risk_observations(f: IndicatorFrame, cls_: SignalType) -> list[str]:
    notes: list[str] = []
    atr_pct, vr, rsi = f.v("atr_pct"), f.v("volume_ratio"), f.v("rsi")
    price = f.close[-1]
    if atr_pct is not None and atr_pct > 2.0:
        notes.append(f"High volatility: ATR is {atr_pct:.2f}% of price per bar.")
    if vr is not None and vr < 0.5:
        notes.append(f"Thin participation: volume is {vr:.2f}x its 20-bar average.")
    if vr is not None and vr > 3.0:
        notes.append(f"Volume spike: {vr:.1f}x average; moves may be news-driven.")
    if cls_.direction > 0:
        res = f.sr.get("nearest_resistance")
        if res and (res - price) / price * 100 < 0.5:
            notes.append(f"Price is within 0.5% of estimated resistance {res:.6g}.")
        if rsi is not None and rsi > 75:
            notes.append(f"RSI {rsi:.1f} is overbought; late-entry risk.")
        trend = classify_trend(f)["state"]
        if trend in ("DOWNTREND", "WEAK_DOWNTREND"):
            notes.append(f"Buy signal is against the prevailing {trend.lower().replace('_', ' ')}.")
    elif cls_.direction < 0:
        sup = f.sr.get("nearest_support")
        if sup and (price - sup) / price * 100 < 0.5:
            notes.append(f"Price is within 0.5% of estimated support {sup:.6g}.")
        if rsi is not None and rsi < 25:
            notes.append(f"RSI {rsi:.1f} is oversold; late-exit risk.")
    return notes


# ------------------------------------------------------------------ registry
STRATEGY_REGISTRY: dict[str, type[Strategy]] = {}


def register(cls: type[Strategy]) -> type[Strategy]:
    if cls.id in STRATEGY_REGISTRY and STRATEGY_REGISTRY[cls.id] is not cls:
        raise ValueError(f"duplicate strategy id '{cls.id}'")
    STRATEGY_REGISTRY[cls.id] = cls
    return cls


def load_strategies() -> dict[str, type[Strategy]]:
    """Import every module in this package so @register decorators run."""
    pkg = importlib.import_module(__package__ or "app.strategies")
    # The built-in library is imported by name: inside the packaged desktop build
    # (PyInstaller) pkgutil cannot list modules stored in the executable archive.
    importlib.import_module(f"{pkg.__name__}.library")
    for mod in pkgutil.iter_modules(pkg.__path__):
        if mod.name != "base":
            importlib.import_module(f"{pkg.__name__}.{mod.name}")
    return STRATEGY_REGISTRY


def classify(direction: int, score: float, strong_at: float = 80.0) -> SignalType:
    if direction > 0:
        return SignalType.STRONG_BUY if score >= strong_at else SignalType.BUY
    if direction < 0:
        return SignalType.STRONG_SELL if score >= strong_at else SignalType.SELL
    return SignalType.NEUTRAL
