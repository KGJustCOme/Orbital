"""Public, read-only market data providers.

Only documented public endpoints are used. No API keys, no account or trading
endpoints. Each provider converts exchange payloads into :class:`Candle` /
:class:`Ticker` records stamped with the provider id and exchange timestamps.
"""
from __future__ import annotations

import asyncio
import json
import time
from abc import ABC, abstractmethod
from typing import Awaitable, Callable

import httpx
import websockets

from ..config import TIMEFRAME_MS
from .models import Candle, Ticker

TickerCallback = Callable[[Ticker], Awaitable[None]]
CandleCallback = Callable[[Candle], Awaitable[None]]

USER_AGENT = "ORBITAL-research-client/1.0"


class ProviderError(RuntimeError):
    pass


class RateLimiter:
    """Async token bucket: ``rate`` requests per second, burst of ``capacity``."""

    def __init__(self, rate: float, capacity: int):
        self.rate = rate
        self.capacity = capacity
        self._tokens = float(capacity)
        self._updated = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self, cost: float = 1.0) -> None:
        async with self._lock:
            while True:
                now = time.monotonic()
                self._tokens = min(self.capacity, self._tokens + (now - self._updated) * self.rate)
                self._updated = now
                if self._tokens >= cost:
                    self._tokens -= cost
                    return
                await asyncio.sleep((cost - self._tokens) / self.rate)


def _now_ms() -> int:
    return int(time.time() * 1000)


def _f(x) -> float | None:
    if x is None or x == "":
        return None
    return float(x)


class MarketDataProvider(ABC):
    name: str = "base"
    supports_websocket: bool = False

    def __init__(self, client: httpx.AsyncClient | None = None):
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(10.0, connect=5.0), headers={"User-Agent": USER_AGENT})
        self._owns_client = client is None

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    @abstractmethod
    def to_exchange_symbol(self, symbol: str) -> str: ...

    @abstractmethod
    async def fetch_candles(self, symbol: str, timeframe: str, limit: int = 500,
                            end_time: int | None = None) -> list[Candle]: ...

    @abstractmethod
    async def fetch_tickers(self, symbols: list[str]) -> list[Ticker]: ...

    async def list_symbols(self) -> set[str]:
        return set()

    async def stream(self, symbols: list[str], timeframe: str,
                     on_ticker: TickerCallback, on_candle: CandleCallback) -> None:
        raise ProviderError(f"{self.name} has no websocket support")

    async def _get(self, url: str, params: dict | None = None):
        try:
            resp = await self._client.get(url, params=params)
        except httpx.HTTPError as exc:
            raise ProviderError(f"{self.name}: network error {type(exc).__name__}: {exc}") from exc
        if resp.status_code in (418, 429):
            retry = resp.headers.get("Retry-After", "?")
            raise ProviderError(f"{self.name}: rate limited (HTTP {resp.status_code}, retry after {retry}s)")
        if resp.status_code >= 400:
            raise ProviderError(f"{self.name}: HTTP {resp.status_code}: {resp.text[:200]}")
        try:
            return resp.json()
        except ValueError as exc:
            raise ProviderError(f"{self.name}: invalid JSON response") from exc


# --------------------------------------------------------------------------- Binance
class BinanceProvider(MarketDataProvider):
    """Binance spot public market data (data-api.binance.vision mirror, api.binance.com fallback)."""

    name = "binance"
    supports_websocket = True
    REST_BASES = ["https://data-api.binance.vision", "https://api.binance.com"]
    WS_BASES = ["wss://data-stream.binance.vision", "wss://stream.binance.com:9443"]

    def __init__(self, client: httpx.AsyncClient | None = None):
        super().__init__(client)
        # Binance allows 6000 request-weight/min; stay well below.
        self.limiter = RateLimiter(rate=8, capacity=20)
        self._base_idx = 0

    def to_exchange_symbol(self, symbol: str) -> str:
        return symbol.replace("/", "").upper()

    async def _api(self, path: str, params: dict | None = None, weight: float = 1):
        await self.limiter.acquire(min(weight, self.limiter.capacity))
        last_exc: Exception | None = None
        for i in range(len(self.REST_BASES)):
            base = self.REST_BASES[(self._base_idx + i) % len(self.REST_BASES)]
            try:
                data = await self._get(base + path, params)
                self._base_idx = (self._base_idx + i) % len(self.REST_BASES)
                return data
            except ProviderError as exc:
                last_exc = exc
                if "HTTP 4" in str(exc) and "rate limited" not in str(exc):
                    raise  # bad request: another host won't help
        raise last_exc or ProviderError("binance: no REST host reachable")

    async def fetch_candles(self, symbol: str, timeframe: str, limit: int = 500,
                            end_time: int | None = None) -> list[Candle]:
        params: dict = {"symbol": self.to_exchange_symbol(symbol), "interval": timeframe,
                        "limit": max(1, min(limit, 1000))}
        if end_time is not None:
            params["endTime"] = end_time
        rows = await self._api("/api/v3/klines", params, weight=2)
        now = _now_ms()
        out = []
        for r in rows:
            out.append(Candle(
                symbol=symbol, timeframe=timeframe, open_time=int(r[0]), close_time=int(r[6]),
                open=float(r[1]), high=float(r[2]), low=float(r[3]), close=float(r[4]),
                volume=float(r[5]), quote_volume=_f(r[7]), source=self.name,
                closed=int(r[6]) < now))
        return out

    async def fetch_tickers(self, symbols: list[str]) -> list[Ticker]:
        ex = [self.to_exchange_symbol(s) for s in symbols]
        back = dict(zip(ex, symbols))
        rows = await self._api("/api/v3/ticker/24hr",
                               {"symbols": json.dumps(ex, separators=(",", ":"))}, weight=4)
        recv = _now_ms()
        return [self._ticker_from_rest(r, back[r["symbol"]], recv) for r in rows if r["symbol"] in back]

    def _ticker_from_rest(self, r: dict, symbol: str, recv: int) -> Ticker:
        return Ticker(symbol=symbol, price=float(r["lastPrice"]), open_24h=_f(r.get("openPrice")),
                      high_24h=_f(r.get("highPrice")), low_24h=_f(r.get("lowPrice")),
                      change_pct=_f(r.get("priceChangePercent")), volume=_f(r.get("volume")),
                      quote_volume=_f(r.get("quoteVolume")), source=self.name,
                      ts=int(r.get("closeTime") or recv), received_at=recv)

    async def list_symbols(self) -> set[str]:
        data = await self._api("/api/v3/exchangeInfo", {"permissions": "SPOT"}, weight=20)
        return {f"{s['baseAsset']}/{s['quoteAsset']}" for s in data.get("symbols", [])
                if s.get("status") == "TRADING"}

    async def stream(self, symbols: list[str], timeframe: str,
                     on_ticker: TickerCallback, on_candle: CandleCallback) -> None:
        """Run one combined stream until the connection drops (raises ProviderError)."""
        back = {self.to_exchange_symbol(s).lower(): s for s in symbols}
        streams = []
        for ex in back:
            streams += [f"{ex}@miniTicker", f"{ex}@kline_{timeframe}"]
        last_exc: Exception | None = None
        for base in self.WS_BASES:
            url = f"{base}/stream?streams={'/'.join(streams)}"
            try:
                async with websockets.connect(url, open_timeout=10, close_timeout=2, ping_interval=20,
                                              ping_timeout=20, max_queue=1024) as ws:
                    async for raw in ws:
                        msg = json.loads(raw)
                        data = msg.get("data") or {}
                        ev = data.get("e")
                        sym = back.get(str(data.get("s", "")).lower())
                        if sym is None:
                            continue
                        if ev == "24hrMiniTicker":
                            o, c = _f(data.get("o")), float(data["c"])
                            await on_ticker(Ticker(
                                symbol=sym, price=c, open_24h=o, high_24h=_f(data.get("h")),
                                low_24h=_f(data.get("l")),
                                change_pct=((c - o) / o * 100) if o else None,
                                volume=_f(data.get("v")), quote_volume=_f(data.get("q")),
                                source=self.name, ts=int(data["E"]), received_at=_now_ms()))
                        elif ev == "kline":
                            k = data["k"]
                            await on_candle(Candle(
                                symbol=sym, timeframe=k["i"], open_time=int(k["t"]), close_time=int(k["T"]),
                                open=float(k["o"]), high=float(k["h"]), low=float(k["l"]),
                                close=float(k["c"]), volume=float(k["v"]), quote_volume=_f(k.get("q")),
                                source=self.name, closed=bool(k["x"])))
                raise ProviderError("binance: websocket closed by server")
            except (OSError, websockets.WebSocketException, asyncio.TimeoutError) as exc:
                last_exc = exc
                continue
        raise ProviderError(f"binance: websocket unavailable ({type(last_exc).__name__}: {last_exc})")


# --------------------------------------------------------------------------- OKX
class OkxProvider(MarketDataProvider):
    """OKX public market data (REST only in ORBITAL)."""

    name = "okx"
    BASE = "https://www.okx.com"
    BAR = {"1m": "1m", "3m": "3m", "5m": "5m", "15m": "15m", "30m": "30m",
           "1h": "1H", "4h": "4Hutc", "1d": "1Dutc"}

    def __init__(self, client: httpx.AsyncClient | None = None):
        super().__init__(client)
        self.limiter = RateLimiter(rate=8, capacity=10)   # OKX: 40 req / 2 s for candles

    def to_exchange_symbol(self, symbol: str) -> str:
        return symbol.replace("/", "-").upper()

    async def _api(self, path: str, params: dict):
        await self.limiter.acquire()
        data = await self._get(self.BASE + path, params)
        if str(data.get("code")) != "0":
            raise ProviderError(f"okx: API error {data.get('code')}: {data.get('msg')}")
        return data.get("data", [])

    async def fetch_candles(self, symbol: str, timeframe: str, limit: int = 300,
                            end_time: int | None = None) -> list[Candle]:
        if timeframe not in self.BAR:
            raise ProviderError(f"okx: unsupported timeframe {timeframe}")
        tf_ms = TIMEFRAME_MS[timeframe]
        out: dict[int, Candle] = {}
        after = end_time + 1 if end_time else None
        now = _now_ms()
        while len(out) < limit:
            params = {"instId": self.to_exchange_symbol(symbol), "bar": self.BAR[timeframe],
                      "limit": min(300 if after is None else 100, limit - len(out))}
            path = "/api/v5/market/candles"
            if after is not None:
                params["after"] = after
                path = "/api/v5/market/history-candles"
            rows = await self._api(path, params)
            if not rows:
                break
            for r in rows:
                ot = int(r[0])
                out[ot] = Candle(symbol=symbol, timeframe=timeframe, open_time=ot, close_time=ot + tf_ms - 1,
                                 open=float(r[1]), high=float(r[2]), low=float(r[3]), close=float(r[4]),
                                 volume=float(r[5]), quote_volume=_f(r[7]), source=self.name,
                                 closed=(r[8] == "1") and ot + tf_ms <= now)
            after = min(int(r[0]) for r in rows)
        return sorted(out.values(), key=lambda c: c.open_time)[-limit:]

    async def fetch_tickers(self, symbols: list[str]) -> list[Ticker]:
        rows = await self._api("/api/v5/market/tickers", {"instType": "SPOT"})
        wanted = {self.to_exchange_symbol(s): s for s in symbols}
        recv = _now_ms()
        out = []
        for r in rows:
            sym = wanted.get(r.get("instId"))
            if not sym:
                continue
            last, o = float(r["last"]), _f(r.get("open24h"))
            out.append(Ticker(symbol=sym, price=last, open_24h=o, high_24h=_f(r.get("high24h")),
                              low_24h=_f(r.get("low24h")),
                              change_pct=((last - o) / o * 100) if o else None,
                              volume=_f(r.get("vol24h")), quote_volume=_f(r.get("volCcy24h")),
                              source=self.name, ts=int(r["ts"]), received_at=recv))
        return out

    async def list_symbols(self) -> set[str]:
        rows = await self._api("/api/v5/public/instruments", {"instType": "SPOT"})
        return {r["instId"].replace("-", "/") for r in rows if r.get("state") == "live"}


PROVIDERS: dict[str, type[MarketDataProvider]] = {"binance": BinanceProvider, "okx": OkxProvider}
