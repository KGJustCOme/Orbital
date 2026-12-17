"""Walk-forward historical simulation without look-ahead.

Timeline per bar ``j``:
  1. orders decided at the close of bar j-1 fill at the OPEN of bar j (with slippage + fees)
  2. stop-loss / take-profit are checked against bar j's high/low (stop first if both)
  3. positions are marked at the close of bar j and equity is recorded
  4. the strategy evaluates the frame truncated at bar j (indices 0..j only)

The series is split chronologically into an in-sample segment and an
out-of-sample segment. Each is simulated independently from a fresh balance;
the out-of-sample run only *reads* earlier bars to warm up indicators.
"""
from __future__ import annotations

from typing import Any, Sequence

from ..config import RiskSettings, SimulationSettings
from ..indicators import technical as ta
from ..indicators.analysis import IndicatorFrame, build_frame
from ..market_data.models import Candle
from ..paper_trading.broker import OrderRejected, PaperBroker
from ..paper_trading.metrics import drawdown_series, json_safe, max_drawdown, trade_stats
from ..strategies.base import Strategy

SR_LOOKBACK = 300


def prefix_frame(full: IndicatorFrame, end: int) -> IndicatorFrame:
    """Frame containing only bars 0..end (inclusive). Indicator series are causal,
    so slicing equals recomputing; support/resistance is recomputed on the prefix."""
    j = end + 1
    lo = max(0, j - SR_LOOKBACK)
    sr = ta.support_resistance(full.high[lo:j], full.low[lo:j], full.close[lo:j])
    return IndicatorFrame(full.candles[:j], full.close[:j], full.high[:j], full.low[:j], full.volume[:j],
                          {k: v[:j] for k, v in full.series.items()}, sr)


def simulate(candles: Sequence[Candle], strategy: Strategy, sim: SimulationSettings, risk: RiskSettings,
             trade_from: int, trade_to: int | None = None, min_score: float | None = None) -> dict[str, Any]:
    """Simulate trading on bars [trade_from, trade_to). Earlier bars are used only for warm-up."""
    trade_to = len(candles) if trade_to is None else trade_to
    candles = list(candles[:trade_to])
    min_score = sim.min_signal_score if min_score is None else min_score
    full = build_frame(candles)
    broker = PaperBroker.new(sim, ts=candles[trade_from].open_time if trade_from < len(candles) else 0)
    symbol = candles[0].symbol
    pending: tuple[str, int] | None = None   # ("buy"|"sell", signal bar index)
    equity_curve: list[dict[str, Any]] = []
    signals = 0
    rejected: dict[str, int] = {}
    for j in range(trade_from, len(candles)):
        bar = candles[j]
        if pending:
            action, sig_idx = pending
            pending = None
            pos = broker.open_for(symbol, strategy.id)
            if action == "buy" and pos is None:
                atr = full.series["atr"][sig_idx]
                max_value = broker.equity() * risk.max_position_pct / 100
                try:
                    broker.open_position(symbol, strategy.id, bar.open, bar.open_time, atr, max_value, sig_idx)
                except OrderRejected as exc:
                    key = str(exc).split(" (")[0][:60]
                    rejected[key] = rejected.get(key, 0) + 1
            elif action == "sell" and pos is not None:
                broker.close_position(pos.id, bar.open, bar.open_time, "exit signal", sig_idx)
        broker.check_exits(symbol, bar.open, bar.high, bar.low, bar.close_time)
        broker.mark(symbol, bar.close, bar.close_time)
        equity_curve.append({"t": bar.close_time, "equity": broker.equity()})
        if j >= strategy.min_bars - 1 and j < len(candles) - 1:
            sig = strategy.run(prefix_frame(full, j), symbol, bar.timeframe)
            if sig and sig.direction != 0 and sig.score >= min_score:
                signals += 1
                pending = ("buy" if sig.direction > 0 else "sell", j)
    # close anything still open at the final close for reporting
    last = candles[-1]
    for pos in list(broker.positions.values()):
        broker.close_position(pos.id, last.close, last.close_time, "end of test")
    eq = [p["equity"] for p in equity_curve] or [sim.initial_balance]
    mdd_pct, mdd_abs = max_drawdown(eq)
    closed = [p.to_dict() for p in broker.closed]
    first_px = candles[trade_from].open if trade_from < len(candles) else None
    bh = (last.close / first_px - 1) * 100 if first_px else None
    dd = drawdown_series(eq)
    step = max(1, len(equity_curve) // 400)
    return {
        "start": candles[trade_from].open_time if trade_from < len(candles) else None,
        "end": last.close_time,
        "bars": len(candles) - trade_from,
        "signals": signals,
        "rejected_orders": rejected,
        "final_equity": broker.equity(),
        "return_pct": (broker.equity() / sim.initial_balance - 1) * 100,
        "buy_and_hold_pct": bh,
        "max_drawdown_pct": mdd_pct,
        "max_drawdown_abs": mdd_abs,
        "fees_paid": broker.fees_paid,
        "stats": json_safe(trade_stats(closed)),
        "trades": closed[-200:],
        "equity_curve": [{"t": p["t"], "equity": round(p["equity"], 2), "drawdown": round(dd[i], 3)}
                         for i, p in enumerate(equity_curve) if i % step == 0 or i == len(equity_curve) - 1],
    }


def run_backtest(candles: Sequence[Candle], strategy: Strategy, sim: SimulationSettings, risk: RiskSettings,
                 oos_fraction: float = 0.3) -> dict[str, Any]:
    candles = [c for c in candles if c.closed]
    n = len(candles)
    warm = max(strategy.min_bars, 210)
    if n < warm + 100:
        raise ValueError(f"need at least {warm + 100} closed candles, got {n}")
    split = int(n * (1 - oos_fraction))
    split = max(split, warm + 50)
    in_sample = simulate(candles, strategy, sim, risk, trade_from=warm, trade_to=split)
    out_sample = simulate(candles, strategy, sim, risk, trade_from=split)
    return {
        "symbol": candles[0].symbol, "timeframe": candles[0].timeframe, "strategy": strategy.id,
        "params": strategy.params, "source": candles[-1].source, "bars": n, "warmup_bars": warm,
        "split_time": candles[split].open_time, "oos_fraction": oos_fraction,
        "in_sample": in_sample, "out_of_sample": out_sample,
        "assumptions": {
            "fee_rate": sim.fee_rate, "slippage_bps": sim.slippage_bps,
            "risk_per_trade_pct": sim.risk_per_trade_pct, "stop_atr_multiple": sim.stop_atr_multiple,
            "take_profit_atr_multiple": sim.take_profit_atr_multiple, "min_signal_score": sim.min_signal_score,
            "max_position_pct": risk.max_position_pct, "initial_balance": sim.initial_balance,
            "fills": "signal at bar close, fill at next bar open; stop checked before target",
        },
        "disclaimer": "Historical simulation. Past simulated results do not predict future returns.",
    }
