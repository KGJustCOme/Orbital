"""Shared test fixtures.

SYNTHETIC DATA NOTICE: candles produced here are deterministic test fixtures
(source="test-fixture") used only by the automated tests. The application
itself never generates or displays synthetic market data.
"""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import os, tempfile  # noqa: E401
os.environ.setdefault("ORBITAL_LOG_DIR", tempfile.mkdtemp(prefix="orbital-test-logs-"))  # keep logs/orbital.log clean
os.environ["ORBITAL_FX_AUTOREFRESH"] = "0"   # tests never contact the ECB
os.environ.setdefault("ORBITAL_ALLOWED_HOSTS", "testserver")   # Starlette TestClient's Host header

from app.database.db import Database  # noqa: E402
from app.market_data.models import Candle, Ticker  # noqa: E402

T0 = 1_700_000_000_000
TF_MS = 300_000


def make_candles(n: int = 400, seed: int = 7, symbol: str = "TEST/USDT", tf: str = "5m",
                 start: float = 100.0, drift: float = 0.0, vol: float = 0.01) -> list[Candle]:
    rnd = random.Random(seed)
    out, price = [], start
    tf_ms = {"1m": 60_000, "5m": 300_000, "1h": 3_600_000}[tf]
    for i in range(n):
        o = price
        # regime changes so that crossovers / band touches occur
        d = drift + 0.004 * math.sin(i / 25)
        c = max(0.01, o * math.exp(d + rnd.gauss(0, vol)))
        h = max(o, c) * (1 + abs(rnd.gauss(0, vol / 2)))
        l = min(o, c) * (1 - abs(rnd.gauss(0, vol / 2)))
        v = 100 * (1 + abs(rnd.gauss(0, 0.5)))
        out.append(Candle(symbol, tf, T0 + i * tf_ms, T0 + (i + 1) * tf_ms - 1, o, h, l, c, v, v * c,
                          "test-fixture", True))
        price = c
    return out


def make_ticker(symbol: str, price: float, ts: int = T0, source: str = "test-fixture") -> Ticker:
    return Ticker(symbol, price, price, price, price, 0.0, 1.0, price, source, ts, ts)


@pytest.fixture
def candles() -> list[Candle]:
    return make_candles()


@pytest.fixture
def db(tmp_path) -> Database:
    d = Database(tmp_path / "test.db")
    yield d
    d.close()


class FakeMarket:
    """Offline stand-in for MarketDataService used by engine/API tests."""

    def __init__(self, settings, repo, log, on_ticker=None, on_candle_closed=None):
        self.settings, self.repo, self.log = settings, repo, log
        self.on_ticker, self.on_candle_closed = on_ticker, on_candle_closed
        self.tf = settings.primary_timeframe
        self.symbols = list(settings.symbols)
        self.buffers = {s: make_candles(300, seed=i, symbol=s, tf="5m") for i, s in enumerate(self.symbols)}
        self.tickers = {s: make_ticker(s, b[-1].close, ts=b[-1].close_time) for s, b in self.buffers.items()}
        self.forming, self.unavailable, self.active, self.mode = {}, {}, "fake", "test"

    async def start(self):
        for b in self.buffers.values():
            self.repo.upsert_candles(b)

    async def stop(self):
        pass

    async def close(self):
        pass

    def data_age_s(self, symbol):
        return 1.0

    async def get_candles(self, symbol, timeframe, limit=500):
        return self.buffers[symbol][-limit:]

    async def fetch_history(self, symbol, timeframe, bars):
        return make_candles(bars, seed=3, symbol=symbol, tf="1h")

    def status_dict(self):
        return {"mode": "test", "connected": True, "active_provider": "fake", "providers": {},
                "symbols": self.symbols, "monitored": self.symbols, "unavailable": {}, "fresh_symbols": self.symbols,
                "primary_timeframe": self.tf, "validation_rejects": 0, "gaps_repaired": 0, "last_candle_event": None}

    async def push_candle(self, c: Candle):
        self.buffers[c.symbol].append(c)
        self.repo.upsert_candles([c])
        await self.on_candle_closed(c)
