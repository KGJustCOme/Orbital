"""Instrument catalog: asset classes, provenance, data-quality declarations."""
from app.instruments.catalog import V1_CRYPTO, build_catalog, crypto_instrument_for
from app.instruments.models import AssetClass, Latency, LicenseStatus
from app.instruments.registry import InstrumentRegistry
from app.instruments.sessions import CALENDARS

CAT = {i.id: i for i in build_catalog()}


def test_ids_unique_and_sessions_known():
    ids = [i.id for i in build_catalog()]
    assert len(ids) == len(set(ids))
    assert all(i.session_id in CALENDARS for i in build_catalog())


def test_asset_classes_are_distinguished():
    assert CAT["FX:EURUSD"].asset_class is AssetClass.FOREX
    assert CAT["IDX:NDX"].asset_class is AssetClass.INDEX_CASH
    assert CAT["IDX:SPX"].asset_class is AssetClass.INDEX_CASH
    assert CAT["FUT:GC"].asset_class is AssetClass.FUTURE
    assert CAT["FUT:NQ"].asset_class is AssetClass.FUTURE and CAT["FUT:ES"].asset_class is AssetClass.FUTURE
    assert CAT["MTL:XAUUSD"].asset_class is AssetClass.METAL_SPOT
    assert CAT["CDER:XAUUSDT"].asset_class is AssetClass.CRYPTO_DERIVATIVE
    assert CAT["CRY:BTCUSDT"].asset_class is AssetClass.CRYPTO_SPOT
    # same underlying, different instruments
    assert {CAT[k].underlying for k in ("MTL:XAUUSD", "FUT:GC", "CDER:XAUUSDT")} == {"XAU"}


def test_gold_derivative_is_flagged_as_proxy_in_usdt():
    lst = CAT["CDER:XAUUSDT"].listings[0]
    assert lst.quality.proxy_for == "XAU" and CAT["CDER:XAUUSDT"].quote_ccy == "USDT"


def test_spot_gold_has_no_source():
    assert CAT["MTL:XAUUSD"].listings == ()


def test_every_listing_has_provenance():
    for inst in build_catalog():
        assert inst.quote_ccy
        for lst in inst.listings:
            assert lst.provider and lst.provider_symbol and lst.evidence
            assert isinstance(lst.quality.latency, Latency)
            assert isinstance(lst.license_status, LicenseStatus)


def test_yahoo_futures_never_realtime():
    for k in ("FUT:GC", "FUT:NQ", "FUT:ES"):
        q = CAT[k].listings[0].quality
        assert q.latency is Latency.DELAYED and q.delay_seconds >= 600


def test_flat_1m_pairs_marked_range_unreliable():
    for pair in ("EURUSD", "GBPUSD", "AUDUSD", "NZDUSD"):
        assert "1m" in CAT[f"FX:{pair}"].listings[0].quality.range_unreliable_timeframes
    for pair in ("USDJPY", "EURGBP", "USDCHF", "USDCAD"):
        assert not CAT[f"FX:{pair}"].listings[0].quality.range_unreliable_timeframes


def test_yahoo_restricted_and_not_implemented():
    for inst in build_catalog():
        for lst in inst.listings:
            if lst.provider == "yahoo":
                assert lst.license_status is LicenseStatus.RESTRICTED and not lst.implemented


def test_crypto_v1_pairs_present_and_dynamic_resolution():
    for b in V1_CRYPTO:
        assert CAT[f"CRY:{b}USDT"].v1_symbol == f"{b}/USDT"
    reg = InstrumentRegistry()
    ids = [i.id for i in reg.instruments(["LINK/USDT", "BTC/USDT"])]
    assert "CRY:LINKUSDT" in ids and ids.count("CRY:BTCUSDT") == 1
    assert crypto_instrument_for("link/eur").quote_ccy == "EUR"


def test_crypto_note_states_real_quote_currency():
    reg = InstrumentRegistry()
    insts = {i.id: i for i in reg.instruments(["LINK/USDT", "BTC/EUR", "ETH/BTC"])}
    assert insts["CRY:BTCUSDT"].notes == "Quoted in USDT (a stablecoin), not USD."
    assert insts["CRY:LINKUSDT"].notes == "Quoted in USDT (a stablecoin), not USD."
    assert insts["CRY:BTCEUR"].notes == "Quoted in EUR." and insts["CRY:BTCEUR"].quote_ccy == "EUR"
    assert insts["CRY:ETHBTC"].notes == "Quoted in BTC."
    for i in insts.values():
        if i.v1_symbol:
            assert i.quote_ccy in i.notes
