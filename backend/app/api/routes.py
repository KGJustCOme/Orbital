"""REST + WebSocket API for the ORBITAL interface."""
from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError, model_validator

from ..backtest.engine import run_backtest
from ..config import VALID_TIMEFRAMES, Settings
from ..core.engine import OrbitalCore
from ..database.db import LATEST_SCHEMA, now_ms
from ..fx.models import RateUnavailable
from ..instruments.registry import InstrumentRegistry
from ..instruments.sessions import CALENDARS
from ..indicators.analysis import build_frame, clean
from ..paper_trading.metrics import drawdown_series, json_safe, trade_stats
from ..strategies.base import STRATEGY_REGISTRY

router = APIRouter(prefix="/api")


def core(request: Request) -> OrbitalCore:
    return request.app.state.core


# ------------------------------------------------------------------ engine
@router.get("/health")
async def health(request: Request) -> dict:
    """Liveness + local dependencies. Never exposes paths, settings or secrets."""
    c = core(request)
    integrity = await asyncio.to_thread(c.db.integrity_check)
    schema = c.db.schema_version()
    market = c.market.status_dict() if c.market else {"mode": "stopped", "connected": False}
    fx = getattr(request.app.state, "fx", None)
    return {
        "ok": integrity == "ok" and schema == LATEST_SCHEMA,
        "version": c.status()["version"], "state": c.state, "time": now_ms(),
        "db": integrity, "schema_version": schema, "schema_expected": LATEST_SCHEMA,
        "market": {"mode": market.get("mode"), "connected": bool(market.get("connected")),
                   "provider": market.get("active_provider")},
        "fx_service": fx is not None,
        "frontend_built": request.app.state.frontend_built,
        "simulation_only": True,
    }


@router.get("/status")
async def status(request: Request) -> dict:
    return core(request).status()


@router.post("/engine/{action}")
async def engine_action(request: Request, action: Literal["start", "stop", "pause", "resume", "restart"]) -> dict:
    c = core(request)
    return await getattr(c, action)()


# ------------------------------------------------------------------ market
@router.get("/market/scanner")
async def scanner(request: Request) -> list[dict]:
    c = core(request)
    rows = []
    symbols = c.settings.market.symbols
    for s in symbols:
        t = c.market.tickers.get(s) if c.market else None
        a = c.analysis.get(s, {"available": False, "reason": "engine not running"})
        rows.append({"symbol": s, "ticker": t.to_dict() if t else None,
                     "data_age_s": c.market.data_age_s(s) if c.market else None,
                     "unavailable": c.market.unavailable.get(s) if c.market else "engine not running",
                     "analysis": a, "blocked": c.risk.blocked_symbols.get(s)})
    return rows


@router.get("/market/candles")
async def candles(request: Request, symbol: str, timeframe: str = "5m",
                  limit: int = Query(300, ge=50, le=1000)) -> dict:
    c = core(request)
    if timeframe not in VALID_TIMEFRAMES:
        raise HTTPException(400, f"timeframe must be one of {VALID_TIMEFRAMES}")
    if not c.market:
        raise HTTPException(503, "Market data service is not running; start ORBITAL CORE.")
    try:
        cs = await c.market.get_candles(symbol.upper(), timeframe, limit)
    except Exception as exc:
        raise HTTPException(502, f"Market data unavailable: {exc}") from exc
    closed = [x for x in cs if x.closed]
    if len(closed) < 30:
        raise HTTPException(503, f"Not enough data for {symbol} {timeframe} ({len(closed)} bars)")
    f = build_frame(closed)
    keys = ["sma_fast", "sma_slow", "ema_fast", "ema_mid", "ema_slow", "ema_trend", "bb_upper", "bb_middle",
            "bb_lower", "rsi", "macd", "macd_signal", "macd_hist", "atr", "volume_ratio"]
    return {
        "symbol": symbol.upper(), "timeframe": timeframe, "source": cs[-1].source, "fetched_at": now_ms(),
        "candles": [{"t": x.open_time, "o": x.open, "h": x.high, "l": x.low, "c": x.close, "v": x.volume,
                     "closed": x.closed} for x in cs],
        "indicators": {k: [clean(v) for v in f.series[k]] for k in keys},
        "levels": f.sr,
    }


@router.get("/market/history-stats")
async def history_stats(request: Request) -> list[dict]:
    return core(request).repo.candle_stats()


# ------------------------------------------------------------------ strategies
class StrategyUpdate(BaseModel):
    enabled: bool | None = None
    trade: bool | None = None
    params: dict[str, float | int | bool | str] | None = None


@router.get("/strategies")
async def strategies(request: Request) -> list[dict]:
    return core(request).strategy_performance()


@router.put("/strategies/{sid}")
async def update_strategy(request: Request, sid: str, body: StrategyUpdate) -> list[dict]:
    c = core(request)
    if sid not in STRATEGY_REGISTRY:
        raise HTTPException(404, f"unknown strategy {sid}")
    s = c.settings.model_copy(deep=True)
    cfg = s.strategies[sid]
    if body.enabled is not None:
        cfg.enabled = body.enabled
    if body.trade is not None:
        cfg.trade = body.trade
    if body.params is not None:
        defaults = STRATEGY_REGISTRY[sid].default_params
        unknown = set(body.params) - set(defaults)
        if unknown:
            raise HTTPException(400, f"unknown parameters: {sorted(unknown)}")
        try:
            STRATEGY_REGISTRY[sid]({**cfg.params, **body.params})
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, f"invalid parameter: {exc}") from exc
        cfg.params = {**cfg.params, **body.params}
    await c.apply_settings(s)
    return c.strategy_performance()


@router.post("/strategies/{sid}/enable-trading")
async def reenable_strategy(request: Request, sid: str) -> dict:
    core(request).enable_strategy_trading(sid)
    return core(request).risk.status()


# ------------------------------------------------------------------ signals
@router.get("/signals")
async def signals(request: Request, limit: int = Query(200, ge=1, le=1000), symbol: str | None = None,
                  strategy: str | None = None, classification: str | None = None,
                  before_id: int | None = None) -> list[dict]:
    return core(request).repo.list_signals(limit, symbol, strategy, classification, before_id)


@router.get("/signals/summary")
async def signals_summary(request: Request) -> list[dict]:
    return core(request).repo.signal_counts()


# ------------------------------------------------------------------ paper trading
@router.get("/paper/account")
async def account(request: Request) -> dict:
    return core(request).account()


@router.get("/paper/positions")
async def positions(request: Request) -> list[dict]:
    return core(request).positions()


@router.get("/paper/closed")
async def closed(request: Request, limit: int = Query(200, ge=1, le=5000)) -> dict:
    c = core(request)
    rows = c.repo.closed_positions(c.broker.started_at, limit)
    # stats over ALL closed positions of the account, independent of the page size
    all_rows = c.repo.closed_stats_rows(c.broker.started_at)
    return {"positions": rows, "total": len(all_rows), "stats": json_safe(trade_stats(all_rows))}


@router.get("/paper/trades")
async def trades(request: Request, limit: int = Query(300, ge=1, le=5000), before_id: int | None = Query(None, ge=1),
                 symbol: str | None = Query(None, max_length=20)) -> list[dict]:
    """Simulated fills of the current account, newest first (stable order: id DESC).
    Page with ``before_id`` = the smallest id of the previous page."""
    c = core(request)
    return c.repo.list_trades(c.broker.started_at, limit, before_id, symbol.upper() if symbol else None)


class ManualOrderBody(BaseModel):
    """A manual SIMULATED order. Nothing is ever sent to an exchange."""
    client_order_id: str = Field(..., min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$",
                                 description="Unique per order; retries with the same id never execute twice")
    symbol: str = Field(..., min_length=3, max_length=20)
    side: Literal["BUY", "SELL"]
    notional: float | None = Field(None, gt=0, le=1e9, allow_inf_nan=False, description="BUY: USDT value before fee")
    position_id: int | None = Field(None, ge=1, description="SELL: open simulated position to sell from")
    qty: float | None = Field(None, gt=0, le=1e15, allow_inf_nan=False,
                              description="SELL: quantity to sell (asset units); omit to sell everything")
    percent: float | None = Field(None, gt=0, le=100, allow_inf_nan=False,
                                  description="SELL: share of the open quantity to sell, 0 < percent <= 100")
    stop_price: float | None = Field(None, gt=0, le=1e12, allow_inf_nan=False)
    take_profit: float | None = Field(None, gt=0, le=1e12, allow_inf_nan=False)

    @model_validator(mode="after")
    def _shape(self) -> "ManualOrderBody":
        self.symbol = self.symbol.strip().upper()
        if self.side == "BUY":
            if self.notional is None:
                raise ValueError("BUY requires notional (USDT)")
            if self.position_id is not None or self.qty is not None or self.percent is not None:
                raise ValueError("BUY does not take position_id, qty or percent")
        else:
            if self.position_id is None:
                raise ValueError("SELL requires position_id")
            if self.notional is not None or self.stop_price is not None or self.take_profit is not None:
                raise ValueError("SELL sells from an open position: notional/stop_price/take_profit not allowed")
            if self.qty is not None and self.percent is not None:
                raise ValueError("SELL takes qty or percent, not both")
        return self


@router.post("/paper/orders", status_code=201)
async def place_order(request: Request, body: ManualOrderBody):
    """Filled -> 201; rejected by a business rule -> 409 (reason stored); a repeated
    ``client_order_id`` replays the stored outcome (200 or 409) with ``duplicate: true``."""
    c = core(request)
    if body.symbol not in c.settings.market.symbols:
        raise HTTPException(400, f"{body.symbol} is not a monitored symbol ({', '.join(c.settings.market.symbols)})")
    rec, duplicate = await c.place_manual_order(body.model_dump())
    payload = {**rec, "duplicate": duplicate, "simulated": True, "account": c.account()}
    if rec["side"] == "SELL" and rec["status"] == "filled":
        split = c.repo.split_for_order(rec["client_order_id"])
        payload["partial"] = split is not None
        payload["closed_position_id"] = split["child_id"] if split else rec["position_id"]
        remaining = c.broker.positions.get(rec["position_id"]) if split else None
        payload["remaining_qty"] = remaining.qty if remaining else (0.0 if not split else None)
    if rec["status"] == "rejected":
        return JSONResponse({"detail": rec["reason"], "order": payload}, status_code=409)
    return JSONResponse(payload, status_code=200 if duplicate else 201)


@router.get("/paper/orders")
async def list_orders(request: Request, limit: int = Query(100, ge=1, le=1000),
                      before_id: int | None = Query(None, ge=1)) -> list[dict]:
    return core(request).repo.list_paper_orders(limit, before_id)


class ResetBody(BaseModel):
    confirm: bool
    initial_balance: float | None = Field(None, gt=0, le=1e9)


@router.post("/paper/reset")
async def reset(request: Request, body: ResetBody) -> dict:
    if not body.confirm:
        raise HTTPException(400, "confirm must be true")
    return await core(request).reset_account(body.initial_balance)


# ------------------------------------------------------------------ risk
class PauseBody(BaseModel):
    reason: str = Field("manual pause from interface", min_length=1, max_length=300)


@router.get("/risk")
async def risk(request: Request) -> dict:
    c = core(request)
    eq = c.broker.equity()
    by_asset: dict[str, float] = {}
    for p in c.broker.positions.values():
        by_asset[p.symbol] = by_asset.get(p.symbol, 0.0) + p.market_value()
    vol = {s: {"atr_pct": a.get("atr_pct"), "volatility": a.get("volatility")}
           for s, a in c.analysis.items() if a.get("available")}
    return {
        **c.risk.status(),
        "metrics": {"equity": eq, "exposure_pct": c.broker.exposure_pct(), "drawdown_pct": c.broker.drawdown_pct(),
                    "peak_equity": c.broker.peak_equity, "open_positions": len(c.broker.positions),
                    "exposure_by_asset": {k: {"value": v, "pct": v / eq * 100 if eq else 0} for k, v in by_asset.items()},
                    "consecutive_losses": trade_stats(c.repo.closed_positions(c.broker.started_at, 500))[
                        "current_consecutive_losses"],
                    "volatility": vol},
        "events": c.repo.risk_events(200),
    }


class ResumeBody(BaseModel):
    # "manual": lift the user's pause only; "automatic": acknowledge the rule-based pause only.
    # Lifting one layer never lifts the other.
    scope: Literal["manual", "automatic"] = "manual"


@router.post("/risk/pause")
async def risk_pause(request: Request, body: PauseBody) -> dict:
    changed = core(request).pause_trading(body.reason)
    return {**core(request).risk.status(), "changed": changed}


@router.post("/risk/resume")
async def risk_resume(request: Request, body: ResumeBody | None = None) -> dict:
    changed = core(request).resume_trading((body or ResumeBody()).scope)
    return {**core(request).risk.status(), "changed": changed}


# ------------------------------------------------------------------ analytics
@router.get("/analytics/portfolio")
async def analytics_portfolio(request: Request, hours: float = Query(24 * 7, gt=0, le=24 * 365)) -> dict:
    c = core(request)
    since = max(c.broker.started_at, now_ms() - int(hours * 3_600_000))
    snaps = c.repo.snapshots(since)
    dd = drawdown_series([s["equity"] for s in snaps])
    for s, d in zip(snaps, dd):
        s["drawdown_window_pct"] = d
    return {"snapshots": snaps, "initial_balance": c.broker.initial_balance, "simulated": True}


@router.get("/analytics/strategies")
async def analytics_strategies(request: Request) -> dict:
    c = core(request)
    rows = sorted(c.repo.closed_stats_rows(c.broker.started_at), key=lambda r: (r["exit_time"], r["id"]))
    curves: dict[str, list[dict[str, Any]]] = {}
    totals: dict[str, float] = {}
    for r in rows:
        totals[r["strategy"]] = totals.get(r["strategy"], 0.0) + r["realized_pnl"]
        curves.setdefault(r["strategy"], []).append({"t": r["exit_time"], "pnl": totals[r["strategy"]]})
    return {"curves": curves, "simulated": True}


# ------------------------------------------------------------------ logs
@router.get("/logs")
async def logs(request: Request, limit: int = Query(300, ge=1, le=2000), level: str | None = None,
               category: str | None = None, before_id: int | None = None) -> list[dict]:
    return core(request).repo.logs(limit, level, category, before_id)


# ------------------------------------------------------------------ settings
@router.get("/settings")
async def get_settings(request: Request) -> dict:
    c = core(request)
    return {"settings": c.settings.model_dump(), "timeframes": VALID_TIMEFRAMES,
            "providers": ["binance", "okx"],
            "strategies": {sid: cls.describe() for sid, cls in STRATEGY_REGISTRY.items()}}


@router.put("/settings")
async def put_settings(request: Request, body: dict[str, Any]) -> dict:
    c = core(request)
    try:
        new = Settings.model_validate(body)
    except ValidationError as exc:
        raise HTTPException(422, [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]) from exc
    await c.apply_settings(new)
    return {"settings": c.settings.model_dump(), "status": c.status()}


# ------------------------------------------------------------------ backtests
class BacktestBody(BaseModel):
    symbol: str
    timeframe: str = "1h"
    strategy: str
    bars: int = Field(1500, ge=400, le=5000)
    oos_fraction: float = Field(0.3, ge=0.1, le=0.5)
    params: dict[str, float | int | bool | str] | None = None


@router.post("/backtests")
async def create_backtest(request: Request, body: BacktestBody) -> dict:
    c = core(request)
    if body.strategy not in STRATEGY_REGISTRY:
        raise HTTPException(404, f"unknown strategy {body.strategy}")
    if body.timeframe not in VALID_TIMEFRAMES:
        raise HTTPException(400, f"timeframe must be one of {VALID_TIMEFRAMES}")
    if not c.market:
        raise HTTPException(503, "Market data service is not running; start ORBITAL CORE.")
    try:
        candles = await c.market.fetch_history(body.symbol.upper(), body.timeframe, body.bars)
    except Exception as exc:
        raise HTTPException(502, f"Historical data unavailable: {exc}") from exc
    params = {**c.settings.strategies[body.strategy].params, **(body.params or {})}
    strat = STRATEGY_REGISTRY[body.strategy](params)
    try:
        result = await asyncio.to_thread(run_backtest, candles, strat, c.settings.simulation, c.settings.risk,
                                         body.oos_fraction)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    result["id"] = c.repo.insert_backtest(result)
    c.log.info("backtest", f"Backtest #{result['id']} {body.strategy} {body.symbol} {body.timeframe}: "
               f"IS {result['in_sample']['return_pct']:+.2f}% / OOS {result['out_of_sample']['return_pct']:+.2f}%")
    return result


@router.get("/backtests")
async def list_backtests(request: Request) -> list[dict]:
    return core(request).repo.list_backtests()


@router.get("/backtests/{bid}")
async def get_backtest(request: Request, bid: int) -> dict:
    r = core(request).repo.get_backtest(bid)
    if not r:
        raise HTTPException(404, "backtest not found")
    r["id"] = bid
    return r


# ------------------------------------------------------------------ v2: instruments, sessions, fx
# Read-only, informational endpoints (Phase 1). They never change engine, broker or account state.
_FALLBACK_REGISTRY = InstrumentRegistry()


@router.get("/instruments")
async def instruments(request: Request) -> dict:
    """Full catalog (unavailable instruments included) with availability, reasons, provider,
    licence status and whether the v1 engine has data for each listing right now."""
    c = core(request)
    reg = getattr(request.app.state, "instruments", None) or _FALLBACK_REGISTRY
    return reg.describe(c.settings, c, now_ms())


@router.get("/sessions/status")
async def sessions_status(request: Request, at: int | None = Query(None, ge=0)) -> dict:
    ts = now_ms() if at is None else at
    return {"at": ts, "calendars": [cal.status(ts) for cal in CALENDARS.values()]}


def _fx(request: Request):
    fx = getattr(request.app.state, "fx", None)
    if fx is None:
        raise HTTPException(503, "FX service not running")
    return fx


@router.get("/fx/rates")
async def fx_rates(request: Request) -> dict:
    return _fx(request).rates_payload()


_CCY = r"^[A-Za-z0-9]{3,5}$"


@router.get("/fx/convert")
async def fx_convert(request: Request, amount: float = Query(..., ge=0, le=1e15),
                     from_ccy: str = Query(..., alias="from", pattern=_CCY),
                     to_ccy: str = Query(..., alias="to", pattern=_CCY)) -> dict:
    fx = _fx(request)
    try:
        conv = fx.converter().convert(amount, from_ccy, to_ccy)
    except RateUnavailable as exc:
        raise HTTPException(404, f"Rate unavailable: {exc}. No rate is fabricated.") from exc
    return {**conv.to_dict(), "source": "ECB", "attribution": fx.rates_payload()["attribution"]}


# ------------------------------------------------------------------ websocket
async def websocket_endpoint(ws: WebSocket) -> None:
    c: OrbitalCore = ws.app.state.core
    await ws.accept()
    q = c.bus.subscribe()
    try:
        await ws.send_json({"type": "hello", "ts": now_ms(), "data": {
            "status": c.status(), "account": c.account(),
            "tickers": [t.to_dict() for t in (c.market.tickers.values() if c.market else [])]}})
        while True:
            msg = await q.get()
            await ws.send_json(msg)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        c.bus.unsubscribe(q)
