"""Market data service: provider failover, live streaming, REST fallback, gap repair, validation."""
from __future__ import annotations

import asyncio
import random
import time
from typing import Any, Awaitable, Callable

from ..config import TIMEFRAME_MS, MarketSettings
from ..database.db import now_ms
from ..database.repository import Repository
from .models import Candle, Ticker, validate_candle, validate_candles, validate_ticker
from .providers import PROVIDERS, MarketDataProvider, ProviderError

BUFFER_BARS = 1000


class ProviderStatus:
    def __init__(self, name: str):
        self.name = name
        self.rest_ok: bool | None = None
        self.ws_connected = False
        self.last_ok: int | None = None
        self.last_error: str | None = None
        self.last_error_at: int | None = None
        self.errors = 0
        self.reconnects = 0

    def ok(self) -> None:
        self.rest_ok, self.last_ok = True, now_ms()

    def fail(self, err: str) -> None:
        self.rest_ok, self.last_error, self.last_error_at = False, err, now_ms()
        self.errors += 1

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


class MarketDataService:
    def __init__(self, settings: MarketSettings, repo: Repository, log,
                 on_ticker: Callable[[Ticker], Awaitable[None]] | None = None,
                 on_candle_closed: Callable[[Candle], Awaitable[None]] | None = None):
        self.settings = settings
        self.repo = repo
        self.log = log
        self.on_ticker = on_ticker
        self.on_candle_closed = on_candle_closed
        self.providers: dict[str, MarketDataProvider] = {n: PROVIDERS[n]() for n in settings.providers}
        self.status: dict[str, ProviderStatus] = {n: ProviderStatus(n) for n in settings.providers}
        self.active: str = settings.providers[0]
        self.tickers: dict[str, Ticker] = {}
        self.buffers: dict[str, list[Candle]] = {}       # primary timeframe, closed bars
        self.forming: dict[str, Candle] = {}
        self.unavailable: dict[str, str] = {}            # symbol -> reason
        self.mode = "stopped"                            # websocket | rest | stopped
        self._tasks: list[asyncio.Task] = []
        self._tf_cache: dict[tuple[str, str], tuple[float, list[Candle]]] = {}
        self.validation_rejects = 0
        self.gaps_repaired = 0
        self.last_candle_event: int | None = None

    @property
    def symbols(self) -> list[str]:
        return [s for s in self.settings.symbols if s not in self.unavailable]

    @property
    def tf(self) -> str:
        return self.settings.primary_timeframe

    # --------------------------------------------------------------- failover
    async def call(self, op: str, fn: Callable[[MarketDataProvider], Awaitable[Any]]) -> Any:
        order = [self.active] + [p for p in self.providers if p != self.active]
        errors = []
        for name in order:
            try:
                result = await fn(self.providers[name])
                self.status[name].ok()
                if name != self.active:
                    self.log.warning("market_data", f"Failed over from {self.active} to {name} for {op}")
                    self.active = name
                return result
            except ProviderError as exc:
                self.status[name].fail(str(exc))
                errors.append(str(exc))
            except Exception as exc:  # malformed payloads etc.
                self.status[name].fail(f"{type(exc).__name__}: {exc}")
                errors.append(f"{name}: {type(exc).__name__}: {exc}")
        raise ProviderError(f"all providers failed for {op}: " + " | ".join(errors))

    # ---------------------------------------------------------------- startup
    async def start(self) -> None:
        self.mode = "starting"
        await self._check_symbols()
        await self.load_history()
        await self.refresh_tickers()
        self._tasks = [asyncio.create_task(self._ticker_loop(), name="ticker_loop"),
                       asyncio.create_task(self._stream_supervisor(), name="stream_supervisor")]

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        for st in self.status.values():
            st.ws_connected = False
        self.mode = "stopped"

    async def close(self) -> None:
        await self.stop()
        for p in self.providers.values():
            await p.close()

    async def _check_symbols(self) -> None:
        self.unavailable.clear()
        try:
            listed = await self.call("symbol list", lambda p: p.list_symbols())
        except ProviderError as exc:
            self.log.warning("market_data", f"Could not verify symbol list: {exc}")
            return
        for s in self.settings.symbols:
            if listed and s not in listed:
                self.unavailable[s] = f"not listed on {self.active}"
                self.log.warning("market_data", f"{s} is not available on {self.active}; it will not be monitored")

    async def load_history(self) -> None:
        tf_ms = TIMEFRAME_MS[self.tf]
        for sym in self.symbols:
            try:
                raw = await self.call(f"history {sym}",
                                      lambda p, s=sym: p.fetch_candles(s, self.tf, self.settings.history_bars))
            except ProviderError as exc:
                self.log.error("market_data", f"History unavailable for {sym}: {exc}")
                self.buffers[sym] = self.repo.get_candles(sym, self.tf, BUFFER_BARS)
                continue
            closed = [c for c in raw if c.closed]
            rep = validate_candles(closed, tf_ms)
            if rep.rejected:
                self.validation_rejects += len(rep.rejected)
                self.log.warning("data_quality", f"{sym}: rejected {len(rep.rejected)} invalid candles",
                                 {"examples": rep.rejected[:3]})
            if rep.gaps:
                self.log.warning("data_quality", f"{sym}: {len(rep.gaps)} gaps in provider history",
                                 {"gaps": rep.gaps[:5]})
            self.repo.upsert_candles(rep.accepted)
            self.buffers[sym] = self.repo.get_candles(sym, self.tf, BUFFER_BARS)
            forming = [c for c in raw if not c.closed]
            if forming:
                self.forming[sym] = forming[-1]
        loaded = {s: len(b) for s, b in self.buffers.items()}
        self.log.success("market_data", f"Loaded {self.tf} history from {self.active} for {len(loaded)} assets",
                         {"bars": loaded})

    # ---------------------------------------------------------------- tickers
    async def refresh_tickers(self) -> None:
        try:
            tickers = await self.call("tickers", lambda p: p.fetch_tickers(self.symbols))
        except ProviderError as exc:
            self.log.error("market_data", f"Ticker refresh failed: {exc}")
            return
        for t in tickers:
            await self._accept_ticker(t, from_stream=False)

    async def _accept_ticker(self, t: Ticker, from_stream: bool) -> None:
        reason = validate_ticker(t)
        if reason:
            self.validation_rejects += 1
            self.log.warning("data_quality", f"Rejected ticker for {t.symbol}: {reason}")
            return
        prev = self.tickers.get(t.symbol)
        if prev and t.ts < prev.ts:
            return  # out-of-order update
        if prev and not from_stream:
            # REST 24h stats are slower than the stream; keep the fresher price
            if prev.ts > t.ts:
                return
        self.tickers[t.symbol] = t
        self.repo.upsert_ticker(t)
        if self.on_ticker:
            await self.on_ticker(t)

    async def _ticker_loop(self) -> None:
        while True:
            await asyncio.sleep(self.settings.ticker_refresh_seconds)
            await self.refresh_tickers()

    # ---------------------------------------------------------------- streams
    async def _stream_supervisor(self) -> None:
        """Prefer the websocket; fall back to REST polling while it is down; reconnect with backoff."""
        backoff = 1.0
        while True:
            prov = self.providers.get(self.active)
            if self.settings.use_websocket and prov and prov.supports_websocket:
                poll = asyncio.create_task(self._rest_poll_loop(initial_delay=15))
                started = time.monotonic()
                try:
                    self.mode = "websocket"
                    self.status[prov.name].ws_connected = True
                    self.log.info("market_data", f"Connecting live stream ({prov.name}) for {len(self.symbols)} assets")
                    await prov.stream(self.symbols, self.tf, self._on_stream_ticker, self._on_stream_candle)
                except asyncio.CancelledError:
                    poll.cancel()
                    raise
                except ProviderError as exc:
                    self.status[prov.name].fail(str(exc))
                    self.log.warning("market_data", f"Live stream interrupted: {exc}")
                except Exception as exc:
                    self.status[prov.name].fail(f"{type(exc).__name__}: {exc}")
                    self.log.error("market_data", f"Live stream error: {type(exc).__name__}: {exc}")
                finally:
                    self.status[prov.name].ws_connected = False
                    self.status[prov.name].reconnects += 1
                    poll.cancel()
                if time.monotonic() - started > 60:
                    backoff = 1.0
                self.mode = "rest"
                delay = min(backoff, 60) + random.uniform(0, 1)
                self.log.info("recovery", f"Reconnecting live stream in {delay:.0f}s (REST polling meanwhile)")
                poller = asyncio.create_task(self._rest_poll_loop(initial_delay=0))
                try:
                    await asyncio.sleep(delay)
                finally:
                    poller.cancel()
                backoff *= 2
            else:
                self.mode = "rest"
                await self._rest_poll_loop(initial_delay=0, forever=True)

    async def _rest_poll_loop(self, initial_delay: float = 0, forever: bool = False) -> None:
        """Poll recent candles over REST. With the websocket up, it only acts if the stream goes silent."""
        await asyncio.sleep(initial_delay)
        while True:
            silent = (self.last_candle_event is None
                      or now_ms() - self.last_candle_event > self.settings.rest_poll_seconds * 1000 * 2)
            if forever or self.mode != "websocket" or silent:
                for sym in self.symbols:
                    try:
                        raw = await self.call(f"poll {sym}", lambda p, s=sym: p.fetch_candles(s, self.tf, 5))
                    except ProviderError as exc:
                        self.log.error("market_data", f"REST poll failed for {sym}: {exc}")
                        continue
                    for c in raw:
                        await self._on_candle(c)
            await asyncio.sleep(self.settings.rest_poll_seconds)

    async def _on_stream_ticker(self, t: Ticker) -> None:
        await self._accept_ticker(t, from_stream=True)

    async def _on_stream_candle(self, c: Candle) -> None:
        self.status[c.source].ok()
        await self._on_candle(c)

    async def _on_candle(self, c: Candle) -> None:
        if c.timeframe != self.tf or c.symbol not in self.buffers:
            return
        self.last_candle_event = now_ms()
        reason = validate_candle(c)
        if reason:
            self.validation_rejects += 1
            self.log.warning("data_quality", f"Rejected {c.symbol} candle: {reason}")
            return
        if not c.closed:
            self.forming[c.symbol] = c
            return
        buf = self.buffers[c.symbol]
        if buf and c.open_time <= buf[-1].open_time:
            if c.open_time == buf[-1].open_time:
                buf[-1] = c
                self.repo.upsert_candles([c])
            return  # already processed
        tf_ms = TIMEFRAME_MS[self.tf]
        if buf and c.open_time - buf[-1].open_time > tf_ms:
            await self._repair_gap(c.symbol, buf[-1].open_time, c.open_time)
        self.repo.upsert_candles([c])
        buf.append(c)
        if len(buf) > BUFFER_BARS:
            del buf[: len(buf) - BUFFER_BARS]
        self.forming.pop(c.symbol, None)
        if self.on_candle_closed:
            await self.on_candle_closed(c)

    async def _repair_gap(self, symbol: str, last_open: int, next_open: int) -> None:
        tf_ms = TIMEFRAME_MS[self.tf]
        missing = (next_open - last_open) // tf_ms - 1
        try:
            raw = await self.call(f"gap {symbol}", lambda p: p.fetch_candles(symbol, self.tf, min(missing + 2, 1000),
                                                                              end_time=next_open - 1))
        except ProviderError as exc:
            self.log.error("data_quality", f"{symbol}: could not repair {missing}-bar gap: {exc}")
            return
        fill = [c for c in raw if c.closed and last_open < c.open_time < next_open]
        rep = validate_candles(fill, tf_ms)
        self.repo.upsert_candles(rep.accepted)
        self.buffers[symbol].extend(rep.accepted)
        self.gaps_repaired += 1
        self.log.info("recovery", f"{symbol}: repaired gap of {missing} bars ({len(rep.accepted)} recovered)")

    # ------------------------------------------------------------------ query
    def data_age_s(self, symbol: str) -> float | None:
        t = self.tickers.get(symbol)
        return (now_ms() - t.received_at) / 1000 if t else None

    async def get_candles(self, symbol: str, timeframe: str, limit: int = 500) -> list[Candle]:
        """Closed candles plus the forming bar (flagged closed=False) when available."""
        if timeframe == self.tf and symbol in self.buffers:
            out = list(self.buffers[symbol][-limit:])
            if symbol in self.forming:
                out.append(self.forming[symbol])
            return out
        key = (symbol, timeframe)
        cached = self._tf_cache.get(key)
        ttl = min(30.0, TIMEFRAME_MS[timeframe] / 1000 / 4)
        if cached and time.monotonic() - cached[0] < ttl and len(cached[1]) >= min(limit, 50):
            return cached[1][-limit:]
        raw = await self.call(f"candles {symbol} {timeframe}",
                              lambda p: p.fetch_candles(symbol, timeframe, min(limit, 1000)))
        rep = validate_candles([c for c in raw if c.closed], TIMEFRAME_MS[timeframe])
        self.repo.upsert_candles(rep.accepted)
        out = rep.accepted + [c for c in raw if not c.closed and validate_candle(c) is None][-1:]
        self._tf_cache[key] = (time.monotonic(), out)
        return out[-limit:]

    async def fetch_history(self, symbol: str, timeframe: str, bars: int) -> list[Candle]:
        """Paginated historical download (closed bars), stored in SQLite."""
        out: dict[int, Candle] = {}
        end: int | None = None
        while len(out) < bars:
            chunk = await self.call(f"history {symbol} {timeframe}",
                                    lambda p, e=end: p.fetch_candles(symbol, timeframe, min(1000, bars - len(out) + 1),
                                                                     end_time=e))
            chunk = [c for c in chunk if c.closed and c.open_time not in out]
            if not chunk:
                break
            for c in chunk:
                out[c.open_time] = c
            end = min(c.open_time for c in chunk) - 1
        rep = validate_candles(list(out.values()), TIMEFRAME_MS[timeframe])
        self.repo.upsert_candles(rep.accepted)
        return rep.accepted[-bars:]

    def status_dict(self) -> dict[str, Any]:
        connected = any(s.ws_connected for s in self.status.values()) or any(
            s.rest_ok for s in self.status.values())
        fresh = [s for s in self.symbols if (self.data_age_s(s) or 1e9) <= self.settings.stale_after_seconds]
        return {
            "mode": self.mode, "active_provider": self.active, "connected": connected,
            "providers": {n: s.to_dict() for n, s in self.status.items()},
            "symbols": self.settings.symbols, "monitored": self.symbols, "unavailable": self.unavailable,
            "fresh_symbols": fresh, "primary_timeframe": self.tf,
            "validation_rejects": self.validation_rejects, "gaps_repaired": self.gaps_repaired,
            "last_candle_event": self.last_candle_event,
        }
