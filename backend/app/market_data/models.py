"""Market data records and validation.

Every record carries its ``source`` (provider id) and its exchange timestamp.
Validation rejects malformed data instead of repairing it: ORBITAL never invents
or interpolates market values.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class Candle:
    symbol: str
    timeframe: str
    open_time: int          # epoch ms (UTC), start of the bar
    close_time: int         # epoch ms (UTC), end of the bar
    open: float
    high: float
    low: float
    close: float
    volume: float           # base-asset volume
    quote_volume: float | None
    source: str
    closed: bool = True     # False while the bar is still forming

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Ticker:
    symbol: str
    price: float
    open_24h: float | None
    high_24h: float | None
    low_24h: float | None
    change_pct: float | None
    volume: float | None        # 24h base volume
    quote_volume: float | None  # 24h quote volume
    source: str
    ts: int                     # exchange event time, epoch ms
    received_at: int            # local receive time, epoch ms

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ValidationReport:
    accepted: list[Candle] = field(default_factory=list)
    rejected: list[tuple[dict[str, Any], str]] = field(default_factory=list)
    gaps: list[tuple[int, int]] = field(default_factory=list)   # (expected_open_time, found_open_time)

    @property
    def ok(self) -> bool:
        return not self.rejected


def _finite(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def validate_candle(c: Candle) -> str | None:
    """Return a reason string if the candle is invalid, else None."""
    for name in ("open", "high", "low", "close", "volume"):
        v = getattr(c, name)
        if not _finite(v):
            return f"{name} is not a finite number"
        if v < 0:
            return f"{name} is negative"
    if min(c.open, c.high, c.low, c.close) <= 0:
        return "non-positive price"
    if c.high < max(c.open, c.close, c.low):
        return "high below open/close/low"
    if c.low > min(c.open, c.close, c.high):
        return "low above open/close/high"
    if c.close_time <= c.open_time:
        return "close_time not after open_time"
    if not c.source:
        return "missing source"
    return None


def validate_candles(candles: list[Candle], timeframe_ms: int | None = None) -> ValidationReport:
    """Validate a series: per-bar sanity, strictly increasing unique open times, gap detection."""
    report = ValidationReport()
    last_open: int | None = None
    for c in sorted(candles, key=lambda x: x.open_time):
        reason = validate_candle(c)
        if reason is None and last_open is not None and c.open_time <= last_open:
            reason = "duplicate or non-increasing open_time"
        if reason:
            report.rejected.append((c.to_dict(), reason))
            continue
        if timeframe_ms and last_open is not None and c.open_time - last_open != timeframe_ms:
            report.gaps.append((last_open + timeframe_ms, c.open_time))
        report.accepted.append(c)
        last_open = c.open_time
    return report


def validate_ticker(t: Ticker) -> str | None:
    if not _finite(t.price) or t.price <= 0:
        return "price is not a positive finite number"
    if t.ts <= 0:
        return "missing timestamp"
    if not t.source:
        return "missing source"
    for name in ("open_24h", "high_24h", "low_24h", "volume", "quote_volume", "change_pct"):
        v = getattr(t, name)
        if v is not None and not _finite(v):
            return f"{name} is not finite"
    return None
