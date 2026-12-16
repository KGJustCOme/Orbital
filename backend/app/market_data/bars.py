"""Multi-market bars/quotes with full provenance and data-quality checks (Phase 1).

Independent of the v1 ``Candle``/``Ticker`` models, which stay untouched. Every bar and quote
carries provider, provider symbol, timestamps, timeframe, currency and data quality.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from ..config import TIMEFRAME_MS
from ..instruments.models import Latency, ProviderListing
from ..instruments.sessions import GapClassification, SessionCalendar, classify_gap

VOLUME_KINDS = ("traded", "tick", "none")
FLAT_RATIO_THRESHOLD = 0.5   # series with >= 50 % flat bars are treated as range-unreliable


class BarValidationError(ValueError):
    pass


@dataclass(frozen=True)
class MarketBar:
    instrument_id: str
    provider: str
    provider_symbol: str
    timeframe: str
    open_time: int
    close_time: int
    open: float
    high: float
    low: float
    close: float
    volume: float | None
    volume_kind: str            # traded | tick | none (e.g. FX indicative quotes)
    currency: str
    latency: Latency
    delay_seconds: int | None
    received_at: int
    quality_flags: frozenset[str] = field(default_factory=frozenset)

    @property
    def is_flat(self) -> bool:
        return self.high == self.low

    def to_dict(self) -> dict[str, Any]:
        return {"instrument_id": self.instrument_id, "provider": self.provider,
                "provider_symbol": self.provider_symbol, "timeframe": self.timeframe,
                "open_time": self.open_time, "close_time": self.close_time, "open": self.open, "high": self.high,
                "low": self.low, "close": self.close, "volume": self.volume, "volume_kind": self.volume_kind,
                "currency": self.currency, "latency": self.latency.value, "delay_seconds": self.delay_seconds,
                "received_at": self.received_at, "quality_flags": sorted(self.quality_flags)}


@dataclass(frozen=True)
class MarketQuote:
    instrument_id: str
    provider: str
    provider_symbol: str
    price: float
    ts: int                     # source timestamp (ms)
    received_at: int
    currency: str
    latency: Latency
    delay_seconds: int | None
    bid: float | None = None
    ask: float | None = None
    quality_flags: frozenset[str] = field(default_factory=frozenset)

    def to_dict(self) -> dict[str, Any]:
        return {"instrument_id": self.instrument_id, "provider": self.provider,
                "provider_symbol": self.provider_symbol, "price": self.price, "bid": self.bid, "ask": self.ask,
                "ts": self.ts, "received_at": self.received_at, "currency": self.currency,
                "latency": self.latency.value, "delay_seconds": self.delay_seconds,
                "quality_flags": sorted(self.quality_flags)}


def _ok_ccy(c: str) -> bool:
    return isinstance(c, str) and 3 <= len(c) <= 5 and c.isalnum() and c.isupper()


def validate_bar(b: MarketBar) -> MarketBar:
    """Reject structurally invalid bars; return the bar with quality flags (e.g. FLAT) added."""
    for name in ("instrument_id", "provider", "provider_symbol"):
        if not getattr(b, name):
            raise BarValidationError(f"missing provenance field '{name}'")
    if b.timeframe not in TIMEFRAME_MS:
        raise BarValidationError(f"unknown timeframe '{b.timeframe}'")
    if not _ok_ccy(b.currency):
        raise BarValidationError(f"invalid currency '{b.currency}'")
    if b.volume_kind not in VOLUME_KINDS:
        raise BarValidationError(f"invalid volume_kind '{b.volume_kind}'")
    prices = (b.open, b.high, b.low, b.close)
    if any(not isinstance(p, (int, float)) or not math.isfinite(p) or p <= 0 for p in prices):
        raise BarValidationError("prices must be finite and positive")
    if b.high < max(b.open, b.close) or b.low > min(b.open, b.close) or b.high < b.low:
        raise BarValidationError("inconsistent OHLC")
    if b.close_time <= b.open_time:
        raise BarValidationError("close_time must be after open_time")
    if b.volume is not None and (not math.isfinite(b.volume) or b.volume < 0):
        raise BarValidationError("volume must be >= 0")
    if b.volume_kind == "none" and b.volume not in (None, 0, 0.0):
        raise BarValidationError("volume_kind 'none' requires no volume")
    if b.received_at <= 0:
        raise BarValidationError("missing received_at")
    flags = set(b.quality_flags)
    if b.is_flat:
        flags.add("FLAT")
    if b.latency is not Latency.REALTIME:
        flags.add(f"LATENCY_{b.latency.value}")
    if flags == set(b.quality_flags):
        return b
    return MarketBar(**{**b.__dict__, "quality_flags": frozenset(flags)})


def flat_bar_ratio(bars: list[MarketBar]) -> float:
    return sum(1 for b in bars if b.is_flat) / len(bars) if bars else 0.0


def is_realtime(listing: ProviderListing) -> bool:
    """Only listings declared REALTIME count as real time (delayed futures never do)."""
    return listing.quality.latency is Latency.REALTIME


def range_metrics_allowed(listing: ProviderListing, timeframe: str,
                          bars: list[MarketBar] | None = None) -> tuple[bool, str | None]:
    """Whether range-based metrics (ATR, Bollinger width, S/R, ranges) may use this series."""
    if timeframe in listing.quality.range_unreliable_timeframes:
        return False, f"{listing.provider} {listing.provider_symbol} {timeframe} bars are flat (high == low)"
    if bars:
        r = flat_bar_ratio(bars)
        if r >= FLAT_RATIO_THRESHOLD:
            return False, f"{r:.0%} of bars are flat (high == low)"
    return True, None


def detect_gaps(bars: list[MarketBar], calendar: SessionCalendar) -> list[GapClassification]:
    """Classify every hole between consecutive bars of one series using the session calendar."""
    if not bars:
        return []
    tf_ms = TIMEFRAME_MS[bars[0].timeframe]
    times = sorted({b.open_time for b in bars})
    return [classify_gap(calendar, prev + tf_ms, nxt, tf_ms)
            for prev, nxt in zip(times, times[1:]) if nxt - prev > tf_ms]
