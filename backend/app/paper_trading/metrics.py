"""Performance statistics for simulated trading results."""
from __future__ import annotations

import math
from typing import Any, Iterable, Sequence


def max_drawdown(equity: Sequence[float]) -> tuple[float, float]:
    """Return (max drawdown %, max drawdown absolute) of an equity curve."""
    peak = -math.inf
    mdd_pct = mdd_abs = 0.0
    for e in equity:
        peak = max(peak, e)
        if peak > 0:
            dd = peak - e
            mdd_abs = max(mdd_abs, dd)
            mdd_pct = max(mdd_pct, dd / peak * 100)
    return mdd_pct, mdd_abs


def drawdown_series(equity: Sequence[float]) -> list[float]:
    out, peak = [], -math.inf
    for e in equity:
        peak = max(peak, e)
        out.append((peak - e) / peak * 100 if peak > 0 else 0.0)
    return out


def merge_partials(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """One entry per simulated POSITION: the parts of a partial sell (rows sharing ``root_id``) are
    summed into a single result, closed at the latest part's exit. Used by the risk rules, so that
    selling a losing position in four pieces counts as one loss, not four. Rows without ``root_id``
    are their own root. Returned newest exit first."""
    groups: dict[Any, dict[str, Any]] = {}
    for i, r in enumerate(rows):
        if r.get("realized_pnl") is None:
            continue
        key = r.get("root_id") or r.get("id") or f"row-{i}"   # rows without ids stand alone
        g = groups.get(key)
        if g is None:
            groups[key] = {"id": key, "root_id": key, "strategy": r.get("strategy"), "realized_pnl": r["realized_pnl"],
                           "entry_fee": r.get("entry_fee") or 0.0, "exit_fee": r.get("exit_fee") or 0.0,
                           "exit_time": r.get("exit_time"), "return_pct": None, "r_multiple": None, "parts": 1}
        else:
            g["realized_pnl"] += r["realized_pnl"]
            g["entry_fee"] += r.get("entry_fee") or 0.0
            g["exit_fee"] += r.get("exit_fee") or 0.0
            g["exit_time"] = max(g["exit_time"] or 0, r.get("exit_time") or 0)
            g["parts"] += 1
    return sorted(groups.values(), key=lambda g: (g["exit_time"] or 0, str(g["id"])), reverse=True)


def trade_stats(trades: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Statistics over closed positions (dicts with realized_pnl, return_pct, r_multiple, fees)."""
    ts = [t for t in trades if t.get("realized_pnl") is not None]
    n = len(ts)
    wins = [t for t in ts if t["realized_pnl"] > 0]
    losses = [t for t in ts if t["realized_pnl"] <= 0]
    gross_win = sum(t["realized_pnl"] for t in wins)
    gross_loss = -sum(t["realized_pnl"] for t in losses)
    rs = [t["r_multiple"] for t in ts if t.get("r_multiple") is not None]
    rets = [t["return_pct"] for t in ts if t.get("return_pct") is not None]
    streak = max_streak = 0
    for t in sorted(ts, key=lambda t: t.get("exit_time") or 0):
        streak = streak + 1 if t["realized_pnl"] <= 0 else 0
        max_streak = max(max_streak, streak)
    current_streak = 0
    for t in sorted(ts, key=lambda t: t.get("exit_time") or 0, reverse=True):
        if t["realized_pnl"] > 0:
            break
        current_streak += 1
    avg_win = gross_win / len(wins) if wins else 0.0
    avg_loss = gross_loss / len(losses) if losses else 0.0
    return {
        "trades": n,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": len(wins) / n * 100 if n else None,
        "total_pnl": sum(t["realized_pnl"] for t in ts),
        "gross_profit": gross_win,
        "gross_loss": gross_loss,
        "profit_factor": (gross_win / gross_loss) if gross_loss > 0 else (None if not wins else math.inf),
        "avg_return_pct": sum(rets) / len(rets) if rets else None,
        "avg_win": avg_win if wins else None,
        "avg_loss": avg_loss if losses else None,
        "reward_risk": (avg_win / avg_loss) if wins and losses and avg_loss > 0 else None,
        "expectancy": sum(t["realized_pnl"] for t in ts) / n if n else None,
        "avg_r": sum(rs) / len(rs) if rs else None,
        "max_consecutive_losses": max_streak,
        "current_consecutive_losses": current_streak,
        "fees": sum((t.get("entry_fee") or 0) + (t.get("exit_fee") or 0) for t in ts),
    }


def json_safe(d: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for k, v in d.items():
        if isinstance(v, float) and not math.isfinite(v):
            out[k] = None if math.isnan(v) else ("inf" if v > 0 else "-inf")
        else:
            out[k] = v
    return out
