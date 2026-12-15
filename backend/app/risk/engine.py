"""Independent risk evaluation for the simulated portfolio.

The risk engine never trades. It (a) gates new simulated entries, (b) watches the
portfolio, strategies and market data, and (c) pauses simulated trading when a
configured limit is breached, recording the reason. Events are emitted only on
state transitions to avoid flooding the log.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from ..config import RiskSettings
from ..paper_trading.broker import PaperBroker
from ..paper_trading.metrics import trade_stats


@dataclass
class RiskEvent:
    ts: int
    level: str        # info | warning | critical
    kind: str
    message: str
    action: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    id: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PreTradeDecision:
    allowed: bool
    max_value: float
    reason: str
    checks: list[dict[str, Any]]


class RiskEngine:
    def __init__(self, settings: RiskSettings):
        self.settings = settings
        self.trading_paused = False
        self.pause_reason: str | None = None
        self.paused_at: int | None = None
        self.blocked_symbols: dict[str, str] = {}
        self.disabled_strategies: dict[str, str] = {}
        self.warnings: dict[str, RiskEvent] = {}   # active warnings by key

    # ------------------------------------------------------------- controls
    def pause(self, ts: int, reason: str, kind: str = "manual_pause") -> RiskEvent | None:
        if self.trading_paused:
            return None
        self.trading_paused, self.pause_reason, self.paused_at = True, reason, ts
        return RiskEvent(ts, "critical", kind, f"Simulated trading paused: {reason}", "pause_trading")

    def resume(self, ts: int, by: str = "user") -> RiskEvent | None:
        if not self.trading_paused:
            return None
        prev = self.pause_reason
        self.trading_paused, self.pause_reason, self.paused_at = False, None, None
        return RiskEvent(ts, "info", "resume", f"Simulated trading resumed by {by} (was paused: {prev})",
                         "resume_trading")

    def enable_strategy(self, ts: int, strategy: str) -> RiskEvent | None:
        if self.disabled_strategies.pop(strategy, None) is None:
            return None
        return RiskEvent(ts, "info", "strategy_reenabled", f"Strategy {strategy} re-enabled for simulated trading",
                         "enable_strategy", {"strategy": strategy})

    # ------------------------------------------------------------ pre-trade
    def pre_trade(self, broker: PaperBroker, symbol: str, strategy: str, atr_pct: float | None) -> PreTradeDecision:
        s = self.settings
        eq = broker.equity()
        checks: list[dict[str, Any]] = []

        def check(name: str, ok: bool, detail: str) -> None:
            checks.append({"name": name, "ok": ok, "detail": detail})

        check("Trading not paused", not self.trading_paused, self.pause_reason or "active")
        check("Strategy enabled", strategy not in self.disabled_strategies,
              self.disabled_strategies.get(strategy, "ok"))
        check("Symbol tradeable", symbol not in self.blocked_symbols, self.blocked_symbols.get(symbol, "ok"))
        check("Open position limit", len(broker.positions) < s.max_open_positions,
              f"{len(broker.positions)}/{s.max_open_positions}")
        check("Volatility within limit", atr_pct is None or atr_pct <= s.max_volatility_pct,
              f"ATR {atr_pct:.2f}% (max {s.max_volatility_pct}%)" if atr_pct is not None else "ATR n/a")
        room_total = eq * s.max_total_exposure_pct / 100 - broker.positions_value()
        room_asset = eq * s.max_asset_exposure_pct / 100 - broker.asset_exposure(symbol)
        room_pos = eq * s.max_position_pct / 100
        max_value = max(0.0, min(room_total, room_asset, room_pos))
        check("Portfolio exposure room", room_total > 0,
              f"{broker.exposure_pct():.1f}% used of {s.max_total_exposure_pct}%")
        check("Asset concentration room", room_asset > 0,
              f"{broker.asset_exposure(symbol) / eq * 100 if eq else 0:.1f}% of {s.max_asset_exposure_pct}%")
        failed = [c for c in checks if not c["ok"]]
        reason = "; ".join(f"{c['name']}: {c['detail']}" for c in failed) if failed else "all checks passed"
        return PreTradeDecision(not failed and max_value > 0, max_value, reason, checks)

    # ------------------------------------------------------------ portfolio
    def evaluate_portfolio(self, broker: PaperBroker, closed: list[dict[str, Any]], ts: int) -> list[RiskEvent]:
        s = self.settings
        events: list[RiskEvent] = []
        dd = broker.drawdown_pct()
        if dd >= s.max_drawdown_pct:
            events += self._warn("drawdown", ts, "critical", f"Simulated drawdown {dd:.2f}% reached limit "
                                 f"{s.max_drawdown_pct}%", {"drawdown_pct": dd})
            if s.pause_on_limit:
                e = self.pause(ts, f"max drawdown {dd:.2f}% >= {s.max_drawdown_pct}%", "drawdown_limit")
                events += [e] if e else []
        elif dd >= s.max_drawdown_pct * 0.7:
            events += self._warn("drawdown", ts, "warning", f"Simulated drawdown {dd:.2f}% is at 70% of the limit",
                                 {"drawdown_pct": dd})
        else:
            events += self._clear("drawdown", ts)

        stats = trade_stats(closed)
        streak = stats["current_consecutive_losses"]
        if streak >= s.max_consecutive_losses:
            events += self._warn("loss_streak", ts, "critical", f"{streak} consecutive simulated losses",
                                 {"streak": streak})
            if s.pause_on_limit:
                e = self.pause(ts, f"{streak} consecutive losses >= {s.max_consecutive_losses}", "loss_streak_limit")
                events += [e] if e else []
        else:
            events += self._clear("loss_streak", ts)

        exp = broker.exposure_pct()
        if exp > s.max_total_exposure_pct * 1.02:   # tolerance for mark-to-market drift
            events += self._warn("exposure", ts, "warning", f"Exposure {exp:.1f}% above limit "
                                 f"{s.max_total_exposure_pct}% (price drift)", {"exposure_pct": exp})
        else:
            events += self._clear("exposure", ts)

        # strategy degradation over each strategy's most recent trades
        by_strat: dict[str, list[dict[str, Any]]] = {}
        for t in closed:
            by_strat.setdefault(t["strategy"], []).append(t)
        for strat, trades in by_strat.items():
            recent = sorted(trades, key=lambda t: t.get("exit_time") or 0)[-max(20, s.degradation_min_trades):]
            st = trade_stats(recent)
            if (st["trades"] >= s.degradation_min_trades and (st["win_rate"] or 0) < s.degradation_min_win_rate
                    and (st["expectancy"] or 0) < 0 and strat not in self.disabled_strategies):
                msg = (f"Strategy {strat} degraded: win rate {st['win_rate']:.0f}% over {st['trades']} recent "
                       f"trades, expectancy {st['expectancy']:.2f} USDT")
                self.disabled_strategies[strat] = msg
                events.append(RiskEvent(ts, "warning", "strategy_degradation", msg, "disable_strategy_trading",
                                        {"strategy": strat, "win_rate": st["win_rate"],
                                         "expectancy": st["expectancy"]}))
        return events

    # --------------------------------------------------------------- market
    def evaluate_market(self, symbol: str, ts: int, bar_move_pct: float | None, atr_pct: float | None,
                        data_age_s: float | None, stale_after_s: float) -> list[RiskEvent]:
        s = self.settings
        events: list[RiskEvent] = []
        reasons = []
        if data_age_s is None or data_age_s > stale_after_s:
            reasons.append("stale or missing market data" if data_age_s is None
                           else f"market data is {data_age_s:.0f}s old")
        if bar_move_pct is not None and abs(bar_move_pct) >= s.abnormal_move_pct:
            reasons.append(f"abnormal {bar_move_pct:+.2f}% move in one bar")
        if atr_pct is not None and atr_pct > s.max_volatility_pct:
            reasons.append(f"volatility ATR {atr_pct:.2f}% above {s.max_volatility_pct}%")
        if reasons:
            reason = "; ".join(reasons)
            if self.blocked_symbols.get(symbol) != reason:
                self.blocked_symbols[symbol] = reason
                events.append(RiskEvent(ts, "warning", "market_condition",
                                        f"{symbol}: new simulated entries blocked ({reason})", "block_symbol",
                                        {"symbol": symbol}))
        elif symbol in self.blocked_symbols:
            prev = self.blocked_symbols.pop(symbol)
            events.append(RiskEvent(ts, "info", "market_condition_cleared",
                                    f"{symbol}: market conditions normal again (was: {prev})", "unblock_symbol",
                                    {"symbol": symbol}))
        return events

    # -------------------------------------------------------------- helpers
    def _warn(self, key: str, ts: int, level: str, msg: str, details: dict) -> list[RiskEvent]:
        prev = self.warnings.get(key)
        if prev and prev.level == level:
            prev.details = details
            return []
        ev = RiskEvent(ts, level, key, msg, None, details)
        self.warnings[key] = ev
        return [ev]

    def _clear(self, key: str, ts: int) -> list[RiskEvent]:
        prev = self.warnings.pop(key, None)
        if not prev:
            return []
        return [RiskEvent(ts, "info", f"{key}_cleared", f"{key.replace('_', ' ').capitalize()} back within limits")]

    def status(self) -> dict[str, Any]:
        return {
            "trading_paused": self.trading_paused, "pause_reason": self.pause_reason, "paused_at": self.paused_at,
            "blocked_symbols": dict(self.blocked_symbols), "disabled_strategies": dict(self.disabled_strategies),
            "active_warnings": [w.to_dict() for w in self.warnings.values()],
            "limits": self.settings.model_dump(),
        }
