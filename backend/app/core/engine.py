"""ORBITAL CORE — the autonomous algorithmic engine.

Lifecycle: stopped -> starting -> running <-> paused -> stopping -> stopped
(error: start failed, retried automatically with backoff).

While *running*, every closed candle of the primary timeframe triggers:
indicators -> market-condition risk checks -> every enabled strategy ->
signal recording -> risk pre-trade checks -> simulated execution -> portfolio risk.
While *paused*, market data keeps flowing and protective stops stay active,
but strategies are not evaluated and no new simulated positions are opened.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

from ..config import Settings
from ..database.db import Database, now_ms
from ..database.repository import Repository
from ..indicators.analysis import MIN_BARS, build_frame, snapshot
from ..market_data.models import Candle, Ticker
from ..market_data.service import MarketDataService
from ..paper_trading.broker import OrderRejected, PaperBroker
from ..paper_trading.metrics import json_safe, trade_stats
from ..risk.engine import RiskEngine, RiskEvent
from ..strategies.base import STRATEGY_REGISTRY, Signal, Strategy, load_strategies
from .events import ActivityLog, EventBus

VERSION = "1.0.0"


class OrbitalCore:
    def __init__(self, db: Database, bus: EventBus | None = None, market_factory=MarketDataService):
        self.db = db
        self.repo = Repository(db)
        self.bus = bus or EventBus()
        self.log = ActivityLog(db, self.bus)
        self.settings: Settings = self.repo.load_settings()
        load_strategies()
        self._ensure_strategy_settings()
        self.state = "stopped"
        self.state_reason: str | None = None
        self.started_at: int | None = None
        self.market_factory = market_factory
        self.market: MarketDataService | None = None
        self.broker = self._load_broker()
        self.risk = RiskEngine(self.settings.risk)
        self.strategies: dict[str, Strategy] = {}
        self._build_strategies()
        self.analysis: dict[str, dict[str, Any]] = {}            # symbol -> indicator snapshot
        self.evaluations: dict[str, dict[str, Any]] = {}         # "symbol|strategy" -> latest evaluation
        self.counters = {"candles": 0, "evaluations": 0, "signals": 0, "trades": 0, "errors": 0}
        self._tasks: list[asyncio.Task] = []
        self._lock = asyncio.Lock()
        self._pending_tickers: dict[str, dict] = {}
        self._start_task: asyncio.Task | None = None
        self._last_closed_stats: list[dict[str, Any]] = []

    # ------------------------------------------------------------- setup
    def _ensure_strategy_settings(self) -> None:
        changed = False
        for sid, cls in STRATEGY_REGISTRY.items():
            if sid not in self.settings.strategies:
                from ..config import StrategyConfig
                self.settings.strategies[sid] = StrategyConfig(params=dict(cls.default_params))
                changed = True
        if changed:
            self.repo.save_settings(self.settings)

    def _build_strategies(self) -> None:
        self.strategies = {}
        for sid, cls in STRATEGY_REGISTRY.items():
            cfg = self.settings.strategies.get(sid)
            if cfg and cfg.enabled:
                self.strategies[sid] = cls(cfg.params)

    def _load_broker(self) -> PaperBroker:
        b = PaperBroker(settings=self.settings.simulation, store=self.repo)
        if not self.repo.load_broker(b):
            b = PaperBroker.new(self.settings.simulation, self.repo, ts=now_ms())
            self.log.info("paper_trading", f"Created simulated account with {b.initial_balance:,.2f} USDT "
                          "(virtual funds)")
        else:
            self.log.info("paper_trading", f"Restored simulated account: cash {b.cash:,.2f} USDT, "
                          f"{len(b.positions)} open simulated positions")
        return b

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> dict:
        async with self._lock:
            if self.state in ("running", "paused", "starting"):
                return self.status()
            self.state, self.state_reason = "starting", None
            self.bus.publish("status", self.status())
        self.log.info("engine", f"ORBITAL CORE {VERSION} starting")
        self._start_task = asyncio.create_task(self._start_with_retry())
        return self.status()

    async def _start_with_retry(self) -> None:
        delay = 5.0
        while self.state == "starting":
            try:
                self.market = self.market_factory(self.settings.market, self.repo, self.log,
                                                  on_ticker=self._on_ticker, on_candle_closed=self._on_candle_closed)
                await self.market.start()
                for sym in self.market.symbols:
                    info = self._update_analysis(sym)
                    self._refresh_marks(sym)
                    if info:  # display-only evaluation of the latest closed bar; never trades on startup
                        for sid, strat in self.strategies.items():
                            sig = strat.run(info[0], sym, self.market.tf)
                            if sig:
                                self._remember_evaluation(sig)
                self._tasks = [asyncio.create_task(self._snapshot_loop(), name="snapshots"),
                               asyncio.create_task(self._status_loop(), name="status")]
                self.state, self.started_at = "running", now_ms()
                self.log.success("engine", f"ORBITAL CORE running: {len(self.market.symbols)} assets, "
                                 f"{len(self.strategies)} strategies, timeframe {self.market.tf}, "
                                 f"provider {self.market.active}")
                self.bus.publish("status", self.status())
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.counters["errors"] += 1
                self.state_reason = f"{type(exc).__name__}: {exc}"
                self.log.error("engine", f"Start failed: {self.state_reason}. Retrying in {delay:.0f}s")
                if self.market:
                    await self.market.close()
                    self.market = None
                self.bus.publish("status", self.status())
                await asyncio.sleep(delay)
                delay = min(delay * 2, 120)

    async def stop(self) -> dict:
        async with self._lock:
            if self.state == "stopped":
                return self.status()
            self.state = "stopping"
            self.bus.publish("status", self.status())
            if self._start_task and not self._start_task.done():
                self._start_task.cancel()
                await asyncio.gather(self._start_task, return_exceptions=True)
            for t in self._tasks:
                t.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
            self._tasks = []
            if self.market:
                await self.market.close()
                self.market = None
            self.repo.save_account(self.broker, now_ms())
            self.repo.insert_snapshot(now_ms(), self.broker)
            self.state, self.state_reason, self.started_at = "stopped", None, None
        self.log.info("engine", "ORBITAL CORE stopped safely (state persisted)")
        self.bus.publish("status", self.status())
        return self.status()

    async def pause(self) -> dict:
        if self.state == "running":
            self.state = "paused"
            self.log.warning("engine", "ORBITAL CORE paused: strategy evaluation and new simulated entries "
                             "suspended; market data and protective stops remain active")
            self.bus.publish("status", self.status())
        return self.status()

    async def resume(self) -> dict:
        if self.state == "paused":
            self.state = "running"
            self.log.info("engine", "ORBITAL CORE resumed")
            self.bus.publish("status", self.status())
        return self.status()

    async def restart(self) -> dict:
        self.log.info("engine", "ORBITAL CORE restarting")
        await self.stop()
        return await self.start()

    # ------------------------------------------------------------- market events
    async def _on_ticker(self, t: Ticker) -> None:
        self.broker.mark(t.symbol, t.price)
        if any(p.symbol == t.symbol for p in self.broker.positions.values()):
            for pos in self.broker.check_exits(t.symbol, t.price, t.price, t.price, t.ts):
                self._after_close(pos)
        self._pending_tickers[t.symbol] = t.to_dict()

    async def _on_candle_closed(self, c: Candle) -> None:
        self.counters["candles"] += 1
        try:
            frame_info = self._update_analysis(c.symbol)
            if self.state != "running" or frame_info is None:
                return
            frame, snap = frame_info
            bar_move = (c.close / c.open - 1) * 100 if c.open else None
            for ev in self.risk.evaluate_market(c.symbol, now_ms(), bar_move, snap.get("atr_pct"),
                                                self.market.data_age_s(c.symbol) if self.market else None,
                                                self.settings.market.stale_after_seconds):
                self._record_risk_event(ev)
            for sid, strat in self.strategies.items():
                sig = strat.run(frame, c.symbol, c.timeframe)
                self.counters["evaluations"] += 1
                if sig is None:
                    continue
                self._remember_evaluation(sig)
                if sig.direction != 0:
                    self._process_signal(sig, snap)
            self._evaluate_portfolio_risk()
        except Exception as exc:  # never let one bar kill the engine
            self.counters["errors"] += 1
            self.log.error("engine", f"Evaluation error on {c.symbol}: {type(exc).__name__}: {exc}")

    def _remember_evaluation(self, sig: Signal) -> None:
        self.evaluations[f"{sig.symbol}|{sig.strategy}"] = {
            "symbol": sig.symbol, "strategy": sig.strategy, "ts": sig.ts, "classification": sig.classification,
            "score": sig.score, "explanation": sig.explanation, "price": sig.price, "source": sig.source}

    def _update_analysis(self, symbol: str):
        if not self.market:
            return None
        candles = self.market.buffers.get(symbol, [])
        if len(candles) < MIN_BARS:
            self.analysis[symbol] = {"symbol": symbol, "available": False,
                                     "reason": f"insufficient history ({len(candles)} bars)"}
            return None
        frame = build_frame(candles[-500:])
        snap = snapshot(frame)
        snap.update({"symbol": symbol, "timeframe": self.market.tf, "available": True,
                     "updated_at": now_ms()})
        self.analysis[symbol] = snap
        self.repo.save_indicator_snapshot(symbol, self.market.tf, candles[-1].open_time, snap, candles[-1].source)
        self.bus.publish("analysis", snap)
        return frame, snap

    def _refresh_marks(self, symbol: str) -> None:
        if self.market and symbol in self.market.tickers:
            self.broker.mark(symbol, self.market.tickers[symbol].price)

    # ------------------------------------------------------------- signals
    def _process_signal(self, sig: Signal, snap: dict[str, Any]) -> None:
        cfg = self.settings.strategies.get(sig.strategy)
        sim = self.settings.simulation
        pos = self.broker.open_for(sig.symbol, sig.strategy)
        status, reason = "pending", None
        if sig.direction > 0:
            if pos is not None:
                status, reason = "ignored", "simulated position already open for this strategy"
            elif not (cfg and cfg.trade):
                status, reason = "observed", "strategy set to observe-only"
            elif sig.score < sim.min_signal_score:
                status, reason = "below_threshold", f"evidence score {sig.score} < {sim.min_signal_score}"
            else:
                decision = self.risk.pre_trade(self.broker, sig.symbol, sig.strategy, snap.get("atr_pct"))
                if not decision.allowed:
                    status, reason = "rejected_risk", decision.reason
        else:
            if pos is None:
                status, reason = "no_position", "no open simulated position to exit"
        sig.status, sig.status_reason = status, reason
        sid = self.repo.insert_signal(sig)
        if sid is None:
            return  # duplicate (already processed this bar)
        sig.id = sid
        self.counters["signals"] += 1
        if status == "pending":
            try:
                ts = now_ms()
                ref = self._exec_price(sig.symbol, sig.price)
                if sig.direction > 0:
                    p = self.broker.open_position(sig.symbol, sig.strategy, ref, ts, snap.get("atr"),
                                                  decision.max_value, sid)
                    status, reason = "executed", f"opened simulated position #{p.id}"
                    self.counters["trades"] += 1
                    self.log.success("paper_trading",
                                     f"SIM BUY {p.qty:.6g} {sig.symbol} @ {p.entry_price:.6g} [{sig.strategy}] "
                                     f"stop {p.stop_price:.6g} target {p.take_profit:.6g}",
                                     {"position_id": p.id, "signal_id": sid})
                    self.bus.publish("position", p.to_dict())
                else:
                    closed = self.broker.close_position(pos.id, ref, ts, "exit signal", sid)
                    status, reason = "executed", f"closed simulated position #{closed.id}"
                    self.counters["trades"] += 1
                    self._after_close(closed)
            except OrderRejected as exc:
                status, reason = "rejected", str(exc)
            self.repo.update_signal_status(sid, status, reason)
            sig.status, sig.status_reason = status, reason
        self.log.info("signals", f"{sig.classification} {sig.symbol} by {sig.strategy} "
                      f"(evidence {sig.score:.0f}) -> {status}", {"signal_id": sid, "reason": reason})
        self.bus.publish("signal", sig.to_dict())
        self.bus.publish("account", self.account())

    def _exec_price(self, symbol: str, fallback: float) -> float:
        """Reference price for a simulated market order: latest live price, else the signal bar close."""
        if self.market:
            t = self.market.tickers.get(symbol)
            if t and (self.market.data_age_s(symbol) or 1e9) < 30:
                return t.price
        return fallback

    def _after_close(self, pos) -> None:
        self.counters["trades"] += 1 if pos.exit_reason != "exit signal" else 0
        level = "success" if (pos.realized_pnl or 0) > 0 else "warning"
        self.log.log(level, "paper_trading",
                     f"SIM SELL {pos.qty:.6g} {pos.symbol} @ {pos.exit_price:.6g} [{pos.strategy}] "
                     f"{pos.exit_reason}: P&L {pos.realized_pnl:+.2f} USDT ({pos.return_pct:+.2f}%)",
                     {"position_id": pos.id})
        self.bus.publish("position", pos.to_dict())
        self.bus.publish("account", self.account())
        self._evaluate_portfolio_risk()

    # ------------------------------------------------------------- risk
    def _evaluate_portfolio_risk(self) -> None:
        closed = self.repo.closed_positions(self.broker.started_at, limit=500)
        for ev in self.risk.evaluate_portfolio(self.broker, closed, now_ms()):
            self._record_risk_event(ev)

    def _record_risk_event(self, ev: RiskEvent) -> None:
        self.repo.insert_risk_event(ev)
        lvl = {"critical": "error", "warning": "warning"}.get(ev.level, "info")
        self.log.log(lvl, "risk", ev.message, {"risk_event_id": ev.id, "kind": ev.kind})
        self.bus.publish("risk_event", ev.to_dict())

    def pause_trading(self, reason: str) -> None:
        ev = self.risk.pause(now_ms(), reason)
        if ev:
            self._record_risk_event(ev)

    def resume_trading(self) -> None:
        ev = self.risk.resume(now_ms())
        if ev:
            self._record_risk_event(ev)

    def enable_strategy_trading(self, strategy: str) -> None:
        ev = self.risk.enable_strategy(now_ms(), strategy)
        if ev:
            self._record_risk_event(ev)

    # ------------------------------------------------------------- loops
    async def _snapshot_loop(self) -> None:
        while True:
            try:
                snap = self.repo.insert_snapshot(now_ms(), self.broker)
                self.bus.publish("portfolio", snap)
                self._evaluate_portfolio_risk()
                if self.market:
                    for sym in self.market.symbols:
                        age = self.market.data_age_s(sym)
                        if age is None or age > self.settings.market.stale_after_seconds:
                            for ev in self.risk.evaluate_market(sym, now_ms(), None, None, age,
                                                                self.settings.market.stale_after_seconds):
                                self._record_risk_event(ev)
            except Exception as exc:
                self.log.error("engine", f"Snapshot error: {type(exc).__name__}: {exc}")
            await asyncio.sleep(60)

    async def _status_loop(self) -> None:
        last_status = 0.0
        while True:
            await asyncio.sleep(1.0)
            if self._pending_tickers:
                batch, self._pending_tickers = self._pending_tickers, {}
                self.bus.publish("tickers", list(batch.values()))
            if time.monotonic() - last_status >= 3:
                last_status = time.monotonic()
                self.bus.publish("status", self.status())
                self.bus.publish("account", self.account())

    # ------------------------------------------------------------- settings
    async def apply_settings(self, new: Settings) -> dict:
        old = self.settings
        self.repo.save_settings(new)
        self.settings = new
        self.risk.settings = new.risk
        self.broker.settings = new.simulation
        self._build_strategies()
        self.log.info("settings", "Settings updated")
        if new.market != old.market and self.state in ("running", "paused", "starting"):
            self.log.info("settings", "Market settings changed; restarting market data")
            await self.restart()
        return self.status()

    async def reset_account(self, initial_balance: float | None = None) -> dict:
        ts = now_ms()
        for pos in list(self.broker.positions.values()):
            price = pos.last_price or pos.entry_price
            self.broker.close_position(pos.id, price, ts, "account reset")
        if initial_balance:
            self.settings.simulation.initial_balance = initial_balance
            self.repo.save_settings(self.settings)
        self.broker = PaperBroker.new(self.settings.simulation, self.repo, ts=ts)
        self.risk = RiskEngine(self.settings.risk)
        self.log.warning("paper_trading", f"Simulated account reset to {self.broker.initial_balance:,.2f} USDT "
                         "(history retained)")
        self.repo.insert_snapshot(ts, self.broker)
        self.bus.publish("account", self.account())
        return self.account()

    # ------------------------------------------------------------- views
    def status(self) -> dict[str, Any]:
        return {
            "name": "ORBITAL CORE", "version": VERSION, "state": self.state, "state_reason": self.state_reason,
            "started_at": self.started_at, "uptime_s": (now_ms() - self.started_at) / 1000 if self.started_at else 0,
            "strategies_active": list(self.strategies.keys()), "counters": dict(self.counters),
            "market": self.market.status_dict() if self.market else {"mode": "stopped", "connected": False},
            "risk": {"trading_paused": self.risk.trading_paused, "pause_reason": self.risk.pause_reason,
                     "blocked_symbols": len(self.risk.blocked_symbols),
                     "disabled_strategies": list(self.risk.disabled_strategies)},
            "ws_clients": self.bus.subscriber_count, "simulation_only": True,
        }

    def account(self) -> dict[str, Any]:
        return self.broker.account_dict()

    def positions(self) -> list[dict[str, Any]]:
        return [p.to_dict() for p in self.broker.positions.values()]

    def strategy_performance(self) -> list[dict[str, Any]]:
        closed = self.repo.closed_positions(self.broker.started_at, limit=10_000)
        out = []
        for sid, cls in STRATEGY_REGISTRY.items():
            mine = [t for t in closed if t["strategy"] == sid]
            open_pos = [p for p in self.broker.positions.values() if p.strategy == sid]
            cfg = self.settings.strategies.get(sid)
            out.append({**cls.describe(), "enabled": bool(cfg and cfg.enabled), "trade": bool(cfg and cfg.trade),
                        "params": cfg.params if cfg else cls.default_params,
                        "disabled_by_risk": self.risk.disabled_strategies.get(sid),
                        "open_positions": len(open_pos),
                        "unrealized_pnl": sum(p.unrealized_pnl() for p in open_pos),
                        "stats": json_safe(trade_stats(mine)),
                        "latest": [e for k, e in self.evaluations.items() if e["strategy"] == sid]})
        return out
