"""Availability rules (only `permitted` can be available) and the read-only v1 engine view."""
from dataclasses import replace
from types import SimpleNamespace

from app.config import Settings
from app.instruments.availability import (engine_snapshot, engine_view, is_available, listing_reasons,
                                          registered_providers)
from app.instruments.catalog import build_catalog
from app.instruments.models import LicenseStatus
from app.instruments.registry import InstrumentRegistry
from tests.conftest import make_ticker

NOW = 1_800_000_000_000
S = Settings()
REG = registered_providers(S)
BTC = next(i for i in build_catalog() if i.id == "CRY:BTCUSDT")
BINANCE, OKX = BTC.listings


def _core(state="running", symbols=("BTC/USDT",), unavailable=None, tickers=None, market=True):
    m = SimpleNamespace(symbols=list(symbols), unavailable=dict(unavailable or {}), tickers=dict(tickers or {}))
    return SimpleNamespace(state=state, market=m if market else None, settings=S)


def test_registered_providers_are_configured_v1_providers():
    assert REG == {"binance", "okx"}


def test_nothing_in_the_whole_catalog_is_available():
    desc = InstrumentRegistry().describe(S, _core(), NOW)
    assert desc["instruments"], "catalog must not be empty"
    for inst in desc["instruments"]:
        assert inst["available"] is False and inst["unavailable_reasons"]
        for lst in inst["listings"]:
            assert lst["available"] is False and lst["unavailable_reasons"]
            assert lst["license_status"] != "permitted"


def test_unclear_public_api_is_not_an_authorisation():
    codes = [r["code"] for r in listing_reasons(BINANCE, REG)]
    assert codes == ["license_unclear_public_api"]
    assert not is_available(BINANCE, REG)


def test_only_permitted_plus_all_conditions_is_available():
    ok = replace(BINANCE, license_status=LicenseStatus.PERMITTED)
    assert is_available(ok, REG)
    assert not is_available(ok, frozenset())                                  # not registered
    assert not is_available(replace(ok, implemented=False), REG)
    assert not is_available(replace(ok, verified=False), REG)
    assert not is_available(replace(ok, license_status=LicenseStatus.UNKNOWN), REG)


def test_okx_verified_only_where_checked_live():
    cat = {i.id: i for i in build_catalog()}
    okx = {k: next(x for x in cat[k].listings if x.provider == "okx") for k in cat if k.startswith("CRY:")}
    assert okx["CRY:BTCUSDT"].verified is True
    for k, lst in okx.items():
        if k != "CRY:BTCUSDT":
            assert lst.verified is False and "NOT checked live" in lst.evidence
            assert "not_verified" in {r["code"] for r in listing_reasons(lst, REG)}


def test_binance_verified_only_for_original_v1_pairs():
    from app.instruments.catalog import V1_CRYPTO
    reg = InstrumentRegistry()
    insts = {i.id: i for i in reg.instruments(["BTC/USDT", "LINK/USDT", "BTC/EUR", "PEPE/USDT"])}
    for b in V1_CRYPTO:
        lst = next(x for x in insts[f"CRY:{b}USDT"].listings if x.provider == "binance")
        assert lst.verified is True and "orbital.db" in lst.evidence
    for k in ("CRY:LINKUSDT", "CRY:BTCEUR", "CRY:PEPEUSDT"):
        for lst in insts[k].listings:                     # binance AND okx: no evidence -> unverified
            assert lst.verified is False and "NOT checked live" in lst.evidence
            assert "not_verified" in {r["code"] for r in listing_reasons(lst, REG)}


def test_dynamic_pairs_reported_unverified_by_api_view():
    desc = InstrumentRegistry().describe(Settings(market={"symbols": ["BTC/USDT", "LINK/USDT"]}), None, NOW)
    link = next(i for i in desc["instruments"] if i["id"] == "CRY:LINKUSDT")
    assert all(x["verified"] is False and x["available"] is False for x in link["listings"])
    btc = next(i for i in desc["instruments"] if i["id"] == "CRY:BTCUSDT")
    assert {x["provider"]: x["verified"] for x in btc["listings"]} == {"binance": True, "okx": True}


def test_all_failing_reasons_are_reported():
    yahoo = next(i for i in build_catalog() if i.id == "FX:EURUSD").listings[0]
    codes = {r["code"] for r in listing_reasons(yahoo, REG)}
    assert codes == {"not_implemented", "provider_not_registered", "license_restricted"}


def test_yahoo_never_available_and_full_catalog_returned():
    desc = InstrumentRegistry().describe(S, None, NOW)
    ids = {i["id"] for i in desc["instruments"]}
    assert {"FX:EURUSD", "MTL:XAUUSD", "FUT:GC", "IDX:NDX", "CDER:XAUUSDT", "CRY:BTCUSDT"} <= ids
    for inst in desc["instruments"]:
        for lst in inst["listings"]:
            if lst["provider"] == "yahoo":
                assert lst["available"] is False
    gold = next(i for i in desc["instruments"] if i["id"] == "MTL:XAUUSD")
    assert gold["unavailable_reasons"][0]["code"] == "no_source"


# ------------------------------------------------------------------ engine view, one test per table row
def test_running_and_monitored_with_own_provider_data():
    t = make_ticker("BTC/USDT", 50_000.0, ts=NOW - 2000, source="binance")
    in_use, data = engine_view(BTC, BINANCE, engine_snapshot(_core(tickers={"BTC/USDT": t})), NOW + 1000)
    assert in_use is True and data["has_data"] is True and data["source"] == "binance"
    assert data["as_of"] == t.received_at and data["fresh"] is True and data["age_s"] == 3.0


def test_running_but_data_from_other_provider():
    t = make_ticker("BTC/USDT", 50_000.0, ts=NOW, source="binance")
    in_use, data = engine_view(BTC, OKX, engine_snapshot(_core(tickers={"BTC/USDT": t})), NOW)
    assert in_use is True and data["has_data"] is False and "binance" in data["reason"]


def test_running_symbol_unavailable_in_v1():
    snap = engine_snapshot(_core(unavailable={"BTC/USDT": "symbol not listed"}))
    in_use, data = engine_view(BTC, BINANCE, snap, NOW)
    assert in_use is False and data["has_data"] is False and "symbol not listed" in data["reason"]


def test_stopped_engine():
    in_use, data = engine_view(BTC, BINANCE, engine_snapshot(_core(state="stopped", market=False)), NOW)
    assert in_use is False and data["has_data"] is False


def test_transitional_states_are_unknown():
    for st in ("starting", "stopping"):
        in_use, data = engine_view(BTC, BINANCE, engine_snapshot(_core(state=st)), NOW)
        assert in_use is None and data["has_data"] is None


def test_read_error_is_unknown():
    class Boom:
        state = "running"

        @property
        def market(self):
            raise RuntimeError("boom")

    in_use, data = engine_view(BTC, BINANCE, engine_snapshot(Boom()), NOW)
    assert in_use is None and data["has_data"] is None and "unreadable" in data["reason"]


def test_non_crypto_has_no_engine_data():
    eur = next(i for i in build_catalog() if i.id == "FX:EURUSD")
    in_use, data = engine_view(eur, eur.listings[0], engine_snapshot(_core()), NOW)
    assert in_use is False and data["has_data"] is False


def test_engine_view_does_not_mutate_engine_state():
    t = make_ticker("BTC/USDT", 1.0, ts=NOW, source="binance")
    core = _core(tickers={"BTC/USDT": t})
    before = (list(core.market.symbols), dict(core.market.unavailable), dict(core.market.tickers), core.state)
    InstrumentRegistry().describe(S, core, NOW)
    assert before == (core.market.symbols, core.market.unavailable, core.market.tickers, core.state)
