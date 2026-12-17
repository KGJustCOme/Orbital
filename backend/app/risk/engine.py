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
from ..paper_trading.metrics import merge_partials, trade_stats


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
    """Two independent pause layers:

    * ``manual_pause`` — set and cleared ONLY by an explicit user action.
    * ``auto_pause``  — set by a rule (drawdown or loss-streak limit). It is never lifted by the
      rule itself; the user acknowledges it explicitly. An acknowledgement is remembered in
      ``acks`` so the same, unchanged condition does not re-pause trading a few seconds later; the
      rule re-arms when the condition gets worse (a new loss in the streak, a deeper drawdown) or
      clears and happens again. Strategy degradation blocks follow the same acknowledgement rule.

    The whole state round-trips through ``to_state()`` / ``load_state()`` so the core can persist
    it (table ``risk_state``): a restart never silently re-enables simulated trading.
    """

    DRAWDOWN_REARM_PP = 1.0   # an acknowledged drawdown pause re-arms if the drawdown deepens by 1 pp

    def __init__(self, settings: RiskSettings):
        self.settings = settings
        self.manual_pause: dict[str, Any] | None = None   # {"reason", "at"}
        self.auto_pause: dict[str, Any] | None = None     # {"kind", "reason", "at", "value"}
        self.acks: dict[str, float] = {}                  # "loss_streak" | "drawdown" | "strategy:<id>"
        self.blocked_symbols: dict[str, str] = {}
        self.disabled_strategies: dict[str, str] = {}
        self.warnings: dict[str, RiskEvent] = {}   # active warnings by key

    # ------------------------------------------------------------- derived (backwards compatible)
    @property
    def trading_paused(self) -> bool:
        return self.manual_pause is not None or self.auto_pause is not None

    @property
    def pause_reason(self) -> str | None:
        parts = []
        if self.manual_pause:
            parts.append(f"manual pause: {self.manual_pause['reason']}")
        if self.auto_pause:
            parts.append(f"automatic pause: {self.auto_pause['reason']}")
        return "; ".join(parts) or None

    @property
    def paused_at(self) -> int | None:
        ats = [p["at"] for p in (self.manual_pause, self.auto_pause) if p]
        return min(ats) if ats else None

    # ------------------------------------------------------------- persistence
    def to_state(self) -> dict[str, Any]:
        return {"manual_pause": dict(self.manual_pause) if self.manual_pause else None,
                "auto_pause": dict(self.auto_pause) if self.auto_pause else None,
                "acks": dict(self.acks), "disabled_strategies": dict(self.disabled_strategies)}

    def load_state(self, st: dict[str, Any] | None) -> None:
        st = st or {}
        self.manual_pause = dict(st["manual_pause"]) if st.get("manual_pause") else None
        self.auto_pause = dict(st["auto_pause"]) if st.get("auto_pause") else None
        self.acks = dict(st.get("acks") or {})
        self.disabled_strategies = dict(st.get("disabled_strategies") or {})

    # ------------------------------------------------------------- controls
    def pause(self, ts: int, reason: str, kind: str = "manual_pause", value: float | None = None) -> RiskEvent | None:
        """Idempotent: pausing an already paused layer changes nothing and returns None."""
        if kind == "manual_pause":
            if self.manual_pause:
                return None
            self.manual_pause = {"reason": reason, "at": ts}
            return RiskEvent(ts, "critical", kind, f"Simulated trading paused manually: {reason}", "pause_trading",
                             {"layer": "manual"})
        if self.auto_pause:
            return None
        self.auto_pause = {"kind": kind, "reason": reason, "at": ts, "value": value}
        return RiskEvent(ts, "critical", kind, f"Simulated trading paused automatically: {reason}", "pause_trading",
                         {"layer": "automatic", "value": value})

    def resume(self, ts: int, by: str = "user", scope: str = "manual") -> list[RiskEvent]:
        """Lift the ``manual`` pause, acknowledge the ``automatic`` one, or ``all``. Idempotent:
        a layer that is not active is left alone. Lifting the manual pause never touches the
        automatic one (and vice versa)."""
        if scope not in ("manual", "automatic", "all"):
            raise ValueError(f"unknown resume scope {scope!r}")
        events: list[RiskEvent] = []
        if scope in ("manual", "all") and self.manual_pause:
            prev = self.manual_pause["reason"]
            self.manual_pause = None
            events.append(RiskEvent(ts, "info", "resume", f"Manual pause lifted by {by} (was: {prev})",
                                    "resume_trading", {"layer": "manual"}))
        if scope in ("automatic", "all") and self.auto_pause:
            prev = self.auto_pause
            self.auto_pause = None
            ack_key = {"loss_streak_limit": "loss_streak", "drawdown_limit": "drawdown"}.get(prev["kind"])
            if ack_key and prev.get("value") is not None:
                self.acks[ack_key] = float(prev["value"])
            events.append(RiskEvent(ts, "info", "resume", f"Automatic pause acknowledged by {by} (was: {prev['reason']})",
                                    "resume_trading", {"layer": "automatic", "kind": prev["kind"]}))
        return events

    def enable_strategy(self, ts: int, strategy: str, closed_trades: int | None = None) -> RiskEvent | None:
        if self.disabled_strategies.pop(strategy, None) is None:
            return None
        if closed_trades is not None:
            self.acks[f"strategy:{strategy}"] = float(closed_trades)
        return RiskEvent(ts, "info", "strategy_reenabled", f"Strategy {strategy} re-enabled for simulated trading",
                         "enable_strategy", {"strategy": strategy})

    # ------------------------------------------------------------ pre-trade
    def pre_trade(self, broker: PaperBroker, symbol: str, strategy: str, atr_pct: float | None) -> PreTradeDecision:
        s = self.settings
        eq = broker.equity()
        checks: list[dict[str, Any]] = []

        def check(name: str, ok: bool, detail: str) -> None:
            checks.append({"name": name, "ok": ok, "detail": detail})

        check("Manual pause", self.manual_pause is None,
              f"paused manually: {self.manual_pause['reason']}" if self.manual_pause else "not paused")
        check("Automatic pause", self.auto_pause is None,
              f"paused automatically: {self.auto_pause['reason']}" if self.auto_pause else "not paused")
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
    def evaluate_portfolio(self, broker: PaperBroker, closed: list[dict[str, Any]], ts: int,
                           merged: bool = False) -> list[RiskEvent]:
        """``closed``: EVERY closed position of the account (never a page of them). The parts of a
        partial sell are merged per position, so splitting a sale does not inflate loss streaks or
        degradation counts. ``merged=True``: ``closed`` is already ``merge_partials`` output
        (newest exit first)."""
        s = self.settings
        if not merged:
            closed = merge_partials(closed)
        events: list[RiskEvent] = []
        dd = broker.drawdown_pct()
        if dd >= s.max_drawdown_pct:
            events += self._warn("drawdown", ts, "critical", f"Simulated drawdown {dd:.2f}% reached limit "
                                 f"{s.max_drawdown_pct}%", {"drawdown_pct": dd})
            acked = self.acks.get("drawdown")
            if s.pause_on_limit and (acked is None or dd >= acked + self.DRAWDOWN_REARM_PP):
                e = self.pause(ts, f"max drawdown {dd:.2f}% >= {s.max_drawdown_pct}%", "drawdown_limit", dd)
                events += [e] if e else []
        elif dd >= s.max_drawdown_pct * 0.7:
            events += self._warn("drawdown", ts, "warning", f"Simulated drawdown {dd:.2f}% is at 70% of the limit",
                                 {"drawdown_pct": dd})
        else:
            events += self._clear("drawdown", ts)
        if dd < s.max_drawdown_pct:
            self.acks.pop("drawdown", None)       # condition cleared: a new breach pauses again

        streak = 0                                    # newest first: losses until the first win
        for t in closed:
            if t["realized_pnl"] > 0:
                break
            streak += 1
        if streak >= s.max_consecutive_losses:
            events += self._warn("loss_streak", ts, "critical", f"{streak} consecutive simulated losses",
                                 {"streak": streak})
            acked = self.acks.get("loss_streak")
            if s.pause_on_limit and (acked is None or streak > acked):
                e = self.pause(ts, f"{streak} consecutive losses >= {s.max_consecutive_losses}", "loss_streak_limit",
                               streak)
                events += [e] if e else []
        else:
            events += self._clear("loss_streak", ts)
            self.acks.pop("loss_streak", None)

        exp = broker.exposure_pct()
        if exp > s.max_total_exposure_pct * 1.02:   # tolerance for mark-to-market drift
            events += self._warn("exposure", ts, "warning", f"Exposure {exp:.1f}% above limit "
                                 f"{s.max_total_exposure_pct}% (price drift)", {"exposure_pct": exp})
        else:
            events += self._clear("exposure", ts)

        # strategy degradation over each strategy's most recent trades
        # one pass over the newest-first list: per strategy, its count and its most recent trades
        window = max(20, s.degradation_min_trades)
        counts: dict[str, int] = {}
        recent_by: dict[str, list[dict[str, Any]]] = {}
        for t in closed:
            k = t["strategy"]
            counts[k] = counts.get(k, 0) + 1
            if counts[k] <= window:
                recent_by.setdefault(k, []).append(t)
        for strat, recent in recent_by.items():
            st = trade_stats(recent)
            acked = self.acks.get(f"strategy:{strat}")
            if acked is not None and counts[strat] > acked:
                self.acks.pop(f"strategy:{strat}", None)   # new trades since the user re-enabled it
                acked = None
            if (st["trades"] >= s.degradation_min_trades and (st["win_rate"] or 0) < s.degradation_min_win_rate
                    and (st["expectancy"] or 0) < 0 and strat not in self.disabled_strategies and acked is None):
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
            "manual_pause": dict(self.manual_pause) if self.manual_pause else None,
            "automatic_pause": dict(self.auto_pause) if self.auto_pause else None,
            "acknowledgements": dict(self.acks),
            "blocked_symbols": dict(self.blocked_symbols), "disabled_strategies": dict(self.disabled_strategies),
            "active_warnings": [w.to_dict() for w in self.warnings.values()],
            "limits": self.settings.model_dump(),
        }
