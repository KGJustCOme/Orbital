import asyncio
import json

import httpx
import pytest

from app.market_data.models import Candle, validate_candle, validate_candles, validate_ticker
from app.market_data.providers import BinanceProvider, OkxProvider, ProviderError, RateLimiter

from .conftest import T0, TF_MS, make_candles, make_ticker


def _c(**kw):
    base = dict(symbol="X/USDT", timeframe="5m", open_time=T0, close_time=T0 + TF_MS - 1, open=10, high=11,
                low=9, close=10.5, volume=5, quote_volume=50, source="test-fixture", closed=True)
    base.update(kw)
    return Candle(**base)


@pytest.mark.parametrize("kw,reason", [
    ({"high": 9.5}, "high below"),
    ({"low": 10.6}, "low above"),
    ({"close": float("nan")}, "finite"),
    ({"volume": -1}, "negative"),
    ({"open": 0, "low": 0}, "non-positive"),
    ({"close_time": T0}, "close_time"),
    ({"source": ""}, "source"),
])
def test_invalid_candles_rejected(kw, reason):
    assert reason in validate_candle(_c(**kw))


def test_valid_candle_passes():
    assert validate_candle(_c()) is None


def test_series_duplicates_and_gaps():
    cs = make_candles(10)
    dup = cs[:5] + [cs[4]] + cs[7:]       # duplicate bar 4, missing bars 5-6
    rep = validate_candles(dup, TF_MS)
    assert len(rep.rejected) == 1 and "duplicate" in rep.rejected[0][1]
    assert rep.gaps == [(cs[5].open_time, cs[7].open_time)]
    assert [c.open_time for c in rep.accepted] == sorted({c.open_time for c in dup})


def test_ticker_validation():
    assert validate_ticker(make_ticker("A/USDT", 1.5)) is None
    assert "price" in validate_ticker(make_ticker("A/USDT", -1))
    assert "source" in validate_ticker(make_ticker("A/USDT", 1, source=""))


def _mock_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_binance_parsing_and_closed_flag():
    now = 10**13  # far future close_time => forming bar

    def handler(req: httpx.Request):
        assert req.url.path == "/api/v3/klines"
        assert req.url.params["symbol"] == "BTCUSDT"
        return httpx.Response(200, json=[
            [T0, "100", "110", "90", "105", "12.5", T0 + TF_MS - 1, "1300", 10, "0", "0", "0"],
            [T0 + TF_MS, "105", "106", "104", "105.5", "1", now, "105", 1, "0", "0", "0"]])

    async def run():
        p = BinanceProvider(_mock_client(handler))
        cs = await p.fetch_candles("BTC/USDT", "5m", 2)
        assert cs[0].close == 105.0 and cs[0].source == "binance" and cs[0].closed
        assert cs[1].closed is False
    asyncio.run(run())


def test_binance_tickers_and_rate_limit_error():
    def handler(req: httpx.Request):
        if req.url.path == "/api/v3/ticker/24hr":
            syms = json.loads(req.url.params["symbols"])
            assert syms == ["BTCUSDT"]
            return httpx.Response(200, json=[{"symbol": "BTCUSDT", "lastPrice": "50000", "openPrice": "49000",
                                              "highPrice": "51000", "lowPrice": "48000", "priceChangePercent": "2.04",
                                              "volume": "10", "quoteVolume": "500000", "closeTime": T0}])
        return httpx.Response(429, headers={"Retry-After": "5"})

    async def run():
        p = BinanceProvider(_mock_client(handler))
        [t] = await p.fetch_tickers(["BTC/USDT"])
        assert (t.symbol, t.price, t.change_pct, t.ts, t.source) == ("BTC/USDT", 50000, 2.04, T0, "binance")
        with pytest.raises(ProviderError, match="rate limited"):
            await p.fetch_candles("BTC/USDT", "5m", 2)
    asyncio.run(run())


def test_okx_parsing_newest_first_and_errors():
    def handler(req: httpx.Request):
        if req.url.params.get("instId") == "BAD-USDT":
            return httpx.Response(200, json={"code": "51001", "msg": "Instrument ID does not exist", "data": []})
        assert req.url.params["bar"] == "1H"
        return httpx.Response(200, json={"code": "0", "msg": "", "data": [
            [str(T0 + 3_600_000), "2", "3", "1", "2.5", "10", "25", "25", "0"],
            [str(T0), "1", "2.2", "0.9", "2", "10", "20", "20", "1"]]})

    async def run():
        p = OkxProvider(_mock_client(handler))
        cs = await p.fetch_candles("ETH/USDT", "1h", 2)
        assert [c.open_time for c in cs] == [T0, T0 + 3_600_000]
        assert cs[0].closed and not cs[1].closed and cs[0].source == "okx"
        with pytest.raises(ProviderError, match="51001"):
            await p.fetch_candles("BAD/USDT", "1h", 2)
    asyncio.run(run())


def test_rate_limiter_spaces_requests():
    async def run():
        lim = RateLimiter(rate=20, capacity=1)
        loop = asyncio.get_running_loop()
        t = loop.time()
        for _ in range(4):
            await lim.acquire()
        return loop.time() - t
    assert asyncio.run(run()) >= 0.14
