"""Technical indicator calculations (pure Python, causal).

Every function returns a list aligned 1:1 with its input. Positions where the
indicator is not yet defined (warm-up) are ``None``. Values at index ``i`` depend
only on inputs ``0..i`` — no look-ahead — which the test-suite verifies.
"""
from __future__ import annotations

import math
from typing import Sequence

Series = list[float | None]


def sma(values: Sequence[float], period: int) -> Series:
    _check_period(period)
    out: Series = [None] * len(values)
    s = 0.0
    for i, v in enumerate(values):
        s += v
        if i >= period:
            s -= values[i - period]
        if i >= period - 1:
            out[i] = s / period
    return out


def ema(values: Sequence[float | None], period: int) -> Series:
    """EMA seeded with the SMA of the first ``period`` defined values. Leading ``None`` are skipped."""
    _check_period(period)
    out: Series = [None] * len(values)
    k = 2.0 / (period + 1)
    seed: list[float] = []
    prev: float | None = None
    for i, v in enumerate(values):
        if v is None:
            continue
        if prev is None:
            seed.append(v)
            if len(seed) == period:
                prev = sum(seed) / period
                out[i] = prev
            continue
        prev = v * k + prev * (1 - k)
        out[i] = prev
    return out


def _wilder(values: Sequence[float], period: int) -> Series:
    """Wilder smoothing (RMA) seeded with the simple mean of the first ``period`` values."""
    out: Series = [None] * len(values)
    prev: float | None = None
    for i, v in enumerate(values):
        if i < period - 1:
            continue
        if prev is None:
            prev = sum(values[: period]) / period
        else:
            prev = (prev * (period - 1) + v) / period
        out[i] = prev
    return out


def rsi(close: Sequence[float], period: int = 14) -> Series:
    _check_period(period)
    n = len(close)
    out: Series = [None] * n
    if n <= period:
        return out
    gains = [0.0] * n
    losses = [0.0] * n
    for i in range(1, n):
        d = close[i] - close[i - 1]
        gains[i] = max(d, 0.0)
        losses[i] = max(-d, 0.0)
    avg_g = sum(gains[1: period + 1]) / period
    avg_l = sum(losses[1: period + 1]) / period
    out[period] = _rsi_value(avg_g, avg_l)
    for i in range(period + 1, n):
        avg_g = (avg_g * (period - 1) + gains[i]) / period
        avg_l = (avg_l * (period - 1) + losses[i]) / period
        out[i] = _rsi_value(avg_g, avg_l)
    return out


def _rsi_value(avg_gain: float, avg_loss: float) -> float:
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


def macd(close: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[Series, Series, Series]:
    if fast >= slow:
        raise ValueError("fast period must be shorter than slow period")
    ef, es = ema(close, fast), ema(close, slow)
    line: Series = [f - s if f is not None and s is not None else None for f, s in zip(ef, es)]
    sig = ema(line, signal)
    hist: Series = [m - s if m is not None and s is not None else None for m, s in zip(line, sig)]
    return line, sig, hist


def bollinger(close: Sequence[float], period: int = 20, mult: float = 2.0) -> dict[str, Series]:
    _check_period(period)
    n = len(close)
    mid, up, lo, bw, pb = ([None] * n for _ in range(5))
    for i in range(period - 1, n):
        window = close[i - period + 1: i + 1]
        m = sum(window) / period
        sd = math.sqrt(sum((x - m) ** 2 for x in window) / period)
        mid[i], up[i], lo[i] = m, m + mult * sd, m - mult * sd
        bw[i] = (up[i] - lo[i]) / m * 100 if m else None
        width = up[i] - lo[i]
        pb[i] = (close[i] - lo[i]) / width if width > 0 else 0.5
    return {"middle": mid, "upper": up, "lower": lo, "bandwidth": bw, "percent_b": pb}


def true_range(high: Sequence[float], low: Sequence[float], close: Sequence[float]) -> list[float]:
    tr = []
    for i in range(len(close)):
        if i == 0:
            tr.append(high[i] - low[i])
        else:
            pc = close[i - 1]
            tr.append(max(high[i] - low[i], abs(high[i] - pc), abs(low[i] - pc)))
    return tr


def atr(high: Sequence[float], low: Sequence[float], close: Sequence[float], period: int = 14) -> Series:
    _check_period(period)
    return _wilder(true_range(high, low, close), period)


def roc(close: Sequence[float], period: int = 10) -> Series:
    """Rate of change / momentum in percent over ``period`` bars."""
    _check_period(period)
    return [None if i < period or close[i - period] == 0 else (close[i] / close[i - period] - 1) * 100
            for i in range(len(close))]


def volatility(close: Sequence[float], period: int = 20) -> Series:
    """Rolling standard deviation of log returns, in percent per bar."""
    _check_period(period)
    n = len(close)
    out: Series = [None] * n
    rets = [None] + [math.log(close[i] / close[i - 1]) if close[i - 1] > 0 and close[i] > 0 else 0.0
                     for i in range(1, n)]
    for i in range(period, n):
        w = rets[i - period + 1: i + 1]
        m = sum(w) / period
        out[i] = math.sqrt(sum((x - m) ** 2 for x in w) / (period - 1)) * 100 if period > 1 else 0.0
    return out


def volume_ratio(volume: Sequence[float], period: int = 20) -> Series:
    """Current volume divided by the average of the *previous* ``period`` bars."""
    _check_period(period)
    out: Series = [None] * len(volume)
    for i in range(period, len(volume)):
        avg = sum(volume[i - period: i]) / period
        out[i] = volume[i] / avg if avg > 0 else None
    return out


def adx(high: Sequence[float], low: Sequence[float], close: Sequence[float], period: int = 14) -> dict[str, Series]:
    """Average Directional Index with +DI / -DI (Wilder)."""
    _check_period(period)
    n = len(close)
    pdm, mdm = [0.0] * n, [0.0] * n
    for i in range(1, n):
        up, down = high[i] - high[i - 1], low[i - 1] - low[i]
        pdm[i] = up if up > down and up > 0 else 0.0
        mdm[i] = down if down > up and down > 0 else 0.0
    tr = true_range(high, low, close)
    # Wilder smoothing from bar 1 onwards
    str_ = _wilder(tr[1:], period)
    sp = _wilder(pdm[1:], period)
    sm = _wilder(mdm[1:], period)
    pdi: Series = [None] * n
    mdi: Series = [None] * n
    dx: list[float | None] = [None] * n
    for j in range(n - 1):
        i = j + 1
        if str_[j] is None or str_[j] == 0:
            continue
        pdi[i] = 100 * sp[j] / str_[j]
        mdi[i] = 100 * sm[j] / str_[j]
        s = pdi[i] + mdi[i]
        dx[i] = 100 * abs(pdi[i] - mdi[i]) / s if s > 0 else 0.0
    adx_out: Series = [None] * n
    defined = [(i, v) for i, v in enumerate(dx) if v is not None]
    if len(defined) >= period:
        first_i = defined[period - 1][0]
        prev = sum(v for _, v in defined[:period]) / period
        adx_out[first_i] = prev
        for i in range(first_i + 1, n):
            if dx[i] is None:
                continue
            prev = (prev * (period - 1) + dx[i]) / period
            adx_out[i] = prev
    return {"adx": adx_out, "plus_di": pdi, "minus_di": mdi}


def support_resistance(high: Sequence[float], low: Sequence[float], close: Sequence[float],
                       window: int = 3, tolerance_pct: float = 0.4, max_levels: int = 4) -> dict:
    """Estimate support/resistance from confirmed swing pivots, clustered by price proximity.

    A pivot at bar ``i`` is only confirmed ``window`` bars later, so the result
    for a series ending at bar ``t`` uses pivots up to ``t - window`` only.
    """
    n = len(close)
    if n < 2 * window + 1:
        return {"supports": [], "resistances": [], "nearest_support": None, "nearest_resistance": None}
    pivots: list[tuple[float, str]] = []
    for i in range(window, n - window):
        seg_h = high[i - window: i + window + 1]
        seg_l = low[i - window: i + window + 1]
        if high[i] == max(seg_h):
            pivots.append((high[i], "H"))
        if low[i] == min(seg_l):
            pivots.append((low[i], "L"))
    clusters: list[dict] = []
    for price, _kind in sorted(pivots, key=lambda p: p[0]):
        if clusters and abs(price - clusters[-1]["price"]) / clusters[-1]["price"] * 100 <= tolerance_pct:
            c = clusters[-1]
            c["touches"] += 1
            c["price"] += (price - c["price"]) / c["touches"]
        else:
            clusters.append({"price": price, "touches": 1})
    last = close[-1]
    sup = sorted([c for c in clusters if c["price"] < last], key=lambda c: -c["price"])[:max_levels]
    res = sorted([c for c in clusters if c["price"] > last], key=lambda c: c["price"])[:max_levels]
    return {
        "supports": [{"price": c["price"], "touches": c["touches"]} for c in sup],
        "resistances": [{"price": c["price"], "touches": c["touches"]} for c in res],
        "nearest_support": sup[0]["price"] if sup else None,
        "nearest_resistance": res[0]["price"] if res else None,
    }


def _check_period(period: int) -> None:
    if not isinstance(period, int) or period < 1:
        raise ValueError("period must be a positive integer")


def last(series: Series) -> float | None:
    return series[-1] if series else None


def prev(series: Series, k: int = 1) -> float | None:
    return series[-1 - k] if len(series) > k else None
