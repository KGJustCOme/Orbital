"""Static instrument catalog (Phase 1).

Every listing records the evidence it rests on (Phase 0 probes, 2026-12-16 UTC).
Licence decisions by the owner:
* Yahoo: approval revoked / on hold -> ``restricted`` (its ToS prohibit automated collection).
* Binance, OKX public APIs: no explicit clause found -> ``unclear_public_api`` (NOT an authorisation).
Only ``permitted`` listings can ever be available (see availability.py), so in Phase 1 nothing is.
"""
from __future__ import annotations

from .models import AssetClass, DataQuality, Instrument, LicenseStatus, Latency, ProviderListing

CATALOG_VERSION = 1
EVIDENCE = "Phase 0 probe 2026-12-16 08:12 UTC (evidence_phase0b.json)"

YAHOO_NOTE = ("Unofficial endpoint. Yahoo ToS prohibit accessing or collecting data by automated means; "
              "owner decision: Yahoo on hold, not to be used.")
BINANCE_NOTE = "Public market-data API; no explicit licence clause found. Not an authorisation."
OKX_NOTE = "Public market-data API; terms not reviewed. Not an authorisation."
OKX_VERIFIED = frozenset({"BTC-USDT"})   # the only OKX symbol checked live (Phase 0 evidence)
# Binance symbols with evidence: data received by the v1 engine and stored in data\orbital.db
# (candles/tickers source='binance' for exactly these 7 pairs). Any other symbol is unverified.
BINANCE_VERIFIED = frozenset({"BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "ADAUSDT", "DOGEUSDT"})
BINANCE_EVIDENCE = "v1 engine data in data\\orbital.db (candles/tickers source=binance)"

FLAT_1M = frozenset({"1m"})
STABLECOINS = frozenset({"USDT", "USDC", "FDUSD", "DAI", "TUSD"})   # only used for the note text


def _yahoo(symbol: str, quality: DataQuality, verified: bool = True) -> ProviderListing:
    return ProviderListing("yahoo", symbol, LicenseStatus.RESTRICTED, implemented=False, verified=verified,
                           quality=quality, license_note=YAHOO_NOTE, evidence=EVIDENCE)


def _fx(pair: str, name: str, decimals: int, pip: float, flat_1m: bool) -> Instrument:
    q = DataQuality(Latency.DELAYED, delay_seconds=120, official=False,
                    range_unreliable_timeframes=FLAT_1M if flat_1m else frozenset(),
                    notes=("Indicative quotes, volume 0. Measured lag <= 1-2 min (timestamps run ~70-80 s ahead "
                           "of local clock)."
                           + (" ALL 1m bars flat (high == low): range-based metrics disabled at 1m." if flat_1m
                              else "")))
    return Instrument(id=f"FX:{pair}", name=name, asset_class=AssetClass.FOREX, underlying=pair,
                      base_ccy=pair[:3], quote_ccy=pair[3:], session_id="FX_24_5", price_decimals=decimals,
                      pip_size=pip, listings=(_yahoo(f"{pair}=X", q),))


def _crypto(base: str, quote: str = "USDT") -> Instrument:
    q = DataQuality(Latency.REALTIME, delay_seconds=0, official=True, notes="Exchange's own spot market data.")
    return Instrument(
        id=f"CRY:{base}{quote}", name=f"{base}/{quote}", asset_class=AssetClass.CRYPTO_SPOT, underlying=base,
        base_ccy=base, quote_ccy=quote, session_id="CRYPTO_24_7", price_decimals=8, v1_symbol=f"{base}/{quote}",
        notes=(f"Quoted in {quote} (a stablecoin), not USD." if quote in STABLECOINS else f"Quoted in {quote}."),
        listings=(
            ProviderListing("binance", f"{base}{quote}", LicenseStatus.UNCLEAR_PUBLIC_API, implemented=True,
                            verified=f"{base}{quote}" in BINANCE_VERIFIED, quality=q, license_note=BINANCE_NOTE,
                            evidence=BINANCE_EVIDENCE if f"{base}{quote}" in BINANCE_VERIFIED
                            else "symbol added dynamically; NOT checked live"),
            ProviderListing("okx", f"{base}-{quote}", LicenseStatus.UNCLEAR_PUBLIC_API, implemented=True,
                            verified=f"{base}-{quote}" in OKX_VERIFIED, quality=q, license_note=OKX_NOTE,
                            evidence=("BTC-USDT ticker checked live, " + EVIDENCE) if f"{base}-{quote}" in OKX_VERIFIED
                            else "v1 failover provider; this symbol was NOT checked live"),
        ))


V1_CRYPTO = ["BTC", "ETH", "SOL", "BNB", "XRP", "ADA", "DOGE"]

_DELAYED_FUT = DataQuality(Latency.DELAYED, delay_seconds=600, official=False,
                           notes="Last 1m bar ~520 s old while trading: about 10 min delay. NOT real time.")


def build_catalog() -> tuple[Instrument, ...]:
    fx = (
        _fx("EURUSD", "Euro / US Dollar", 5, 0.0001, flat_1m=True),
        _fx("GBPUSD", "British Pound / US Dollar", 5, 0.0001, flat_1m=True),
        _fx("USDJPY", "US Dollar / Japanese Yen", 3, 0.01, flat_1m=False),
        _fx("EURGBP", "Euro / British Pound", 5, 0.0001, flat_1m=False),
        _fx("USDCHF", "US Dollar / Swiss Franc", 5, 0.0001, flat_1m=False),
        _fx("AUDUSD", "Australian Dollar / US Dollar", 5, 0.0001, flat_1m=True),
        _fx("USDCAD", "US Dollar / Canadian Dollar", 5, 0.0001, flat_1m=False),
        _fx("NZDUSD", "New Zealand Dollar / US Dollar", 5, 0.0001, flat_1m=True),
    )
    gold = (
        Instrument(id="MTL:XAUUSD", name="Gold spot (XAU/USD)", asset_class=AssetClass.METAL_SPOT,
                   underlying="XAU", base_ccy="XAU", quote_ccy="USD", session_id="CME_GLOBEX", price_decimals=2,
                   notes="No verified free source for spot gold (Yahoo XAUUSD=X returns 404). Session "
                         "approximated by the CME Globex schedule.", listings=()),
        Instrument(id="FUT:GC", name="COMEX Gold futures (front month)", asset_class=AssetClass.FUTURE,
                   underlying="XAU", quote_ccy="USD", session_id="CME_GLOBEX", price_decimals=1,
                   notes="Futures price: includes carry/basis versus spot.",
                   listings=(_yahoo("GC=F", _DELAYED_FUT),)),
        Instrument(id="CDER:XAUUSDT", name="Binance XAUUSDT TradFi perpetual", asset_class=AssetClass.CRYPTO_DERIVATIVE,
                   underlying="XAU", quote_ccy="USDT", session_id="CRYPTO_24_7", price_decimals=2,
                   notes="Crypto-venue perpetual (contractType TRADIFI_PERPETUAL, underlyingType COMMODITY). "
                         "A proxy, priced in USDT, with funding; not spot gold.",
                   listings=(ProviderListing(
                       "binance_futures", "XAUUSDT", LicenseStatus.UNCLEAR_PUBLIC_API, implemented=False,
                       verified=True,
                       quality=DataQuality(Latency.REALTIME, delay_seconds=0, official=True, proxy_for="XAU",
                                           notes="Kline of the current minute at probe time."),
                       license_note=BINANCE_NOTE, evidence=EVIDENCE),)),
    )
    idx_q = DataQuality(Latency.UNKNOWN, delay_seconds=None, official=False,
                        notes="Delay not measured: market closed during the probe.")
    indices = (
        Instrument(id="IDX:NDX", name="NASDAQ-100 index", asset_class=AssetClass.INDEX_CASH, underlying="NDX",
                   quote_ccy="USD", session_id="US_EQUITY_RTH", price_decimals=2,
                   listings=(_yahoo("^NDX", idx_q),)),
        Instrument(id="IDX:SPX", name="S&P 500 index", asset_class=AssetClass.INDEX_CASH, underlying="SPX",
                   quote_ccy="USD", session_id="US_EQUITY_RTH", price_decimals=2,
                   listings=(_yahoo("^GSPC", idx_q),)),
        Instrument(id="FUT:NQ", name="E-mini NASDAQ-100 futures (front month)", asset_class=AssetClass.FUTURE,
                   underlying="NDX", quote_ccy="USD", session_id="CME_GLOBEX", price_decimals=2,
                   listings=(_yahoo("NQ=F", _DELAYED_FUT),)),
        Instrument(id="FUT:ES", name="E-mini S&P 500 futures (front month)", asset_class=AssetClass.FUTURE,
                   underlying="SPX", quote_ccy="USD", session_id="CME_GLOBEX", price_decimals=2,
                   listings=(_yahoo("ES=F", _DELAYED_FUT),)),
    )
    crypto = tuple(_crypto(b) for b in V1_CRYPTO)
    return fx + gold + indices + crypto


def crypto_instrument_for(v1_symbol: str) -> Instrument:
    """Dynamic catalog entry for any BASE/QUOTE symbol the v1 engine is configured to monitor."""
    base, quote = v1_symbol.upper().split("/", 1)
    return _crypto(base, quote)
