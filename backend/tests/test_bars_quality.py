"""Multi-market bars: provenance validation, flat-bar detection, range-metric guard, gaps, storage."""
from dataclasses import replace

import pytest

from app.database.repository import Repository
from app.instruments.catalog import build_catalog
from app.instruments.models import Latency
from app.instruments.sessions import get_calendar
from app.market_data.bars import (BarValidationError, MarketBar, MarketQuote, detect_gaps, flat_bar_ratio,
                                  is_realtime, range_metrics_allowed, validate_bar)

CAT = {i.id: i for i in build_catalog()}
T0 = 1_797_400_000_000 - 1_797_400_000_000 % 60_000   # Wed 2026-12-16, minute-aligned


def bar(i=0, o=1.07, h=1.0705, low=1.0695, c=1.0702, **kw):
    base = dict(instrument_id="FX:EURUSD", provider="yahoo", provider_symbol="EURUSD=X", timeframe="1m",
                open_time=T0 + i * 60_000, close_time=T0 + (i + 1) * 60_000 - 1, open=o, high=h, low=low, close=c,
                volume=None, volume_kind="none", currency="USD", latency=Latency.DELAYED, delay_seconds=120,
                received_at=T0 + 999_999)
    base.update(kw)
    return MarketBar(**base)


def test_valid_bar_keeps_provenance_and_flags_latency():
    b = validate_bar(bar())
    d = b.to_dict()
    for k in ("provider", "provider_symbol", "open_time", "timeframe", "currency", "latency", "received_at"):
        assert d[k] not in (None, "")
    assert "LATENCY_DELAYED" in b.quality_flags and "FLAT" not in b.quality_flags


@pytest.mark.parametrize("kw", [dict(provider=""), dict(currency="usd"), dict(timeframe="7m"),
                                dict(high=1.0), dict(low=2.0), dict(open=-1.0), dict(open=float("nan")),
                                dict(close_time=T0), dict(volume=-1.0, volume_kind="traded"),
                                dict(volume=5.0), dict(volume_kind="bogus"), dict(received_at=0)])
def test_invalid_bars_rejected(kw):
    with pytest.raises(BarValidationError):
        validate_bar(bar(**kw))


def test_flat_bar_detection():
    flat = validate_bar(bar(o=1.07, h=1.07, low=1.07, c=1.07))
    assert "FLAT" in flat.quality_flags
    assert flat_bar_ratio([flat, validate_bar(bar(1))]) == 0.5
    assert flat_bar_ratio([]) == 0.0


@pytest.mark.parametrize("pair", ["EURUSD", "GBPUSD", "AUDUSD", "NZDUSD"])
def test_range_metrics_blocked_on_flat_1m_pairs(pair):
    lst = CAT[f"FX:{pair}"].listings[0]
    ok, why = range_metrics_allowed(lst, "1m")
    assert not ok and "flat" in why
    assert range_metrics_allowed(lst, "5m")[0]


def test_range_metrics_blocked_by_detected_flat_series():
    lst = CAT["FX:USDJPY"].listings[0]
    flats = [bar(i, h=1.07, low=1.07, o=1.07, c=1.07) for i in range(6)] + [bar(9)]
    ok, why = range_metrics_allowed(lst, "1m", flats)
    assert not ok and "%" in why
    assert range_metrics_allowed(lst, "1m", [bar(i) for i in range(5)])[0]


def test_delayed_futures_not_realtime():
    assert not is_realtime(CAT["FUT:GC"].listings[0])
    assert not is_realtime(CAT["FUT:ES"].listings[0])
    assert is_realtime(CAT["CDER:XAUUSDT"].listings[0])


def test_detect_gaps_distinguishes_expected_and_missing():
    fx = get_calendar("FX_24_5")
    bars = [bar(0), bar(1), bar(5)]                         # 3 missing in-session minutes
    gaps = detect_gaps(bars, fx)
    assert [g.kind for g in gaps] == ["MISSING"] and gaps[0].absent_bars == 3
    fri_close = 1_797_631_200_000                           # 2026-12-18 22:00 UTC (17:00 ET)
    sun_open = 1_797_804_000_000                            # 2026-12-20 22:00 UTC
    wk = [bar(0, open_time=fri_close - 60_000, close_time=fri_close - 1),
          bar(0, open_time=sun_open, close_time=sun_open + 59_999)]
    assert [g.kind for g in detect_gaps(wk, fx)] == ["EXPECTED_CLOSED"]
    assert detect_gaps([], fx) == []


def test_bars_quotes_gaps_storage(db):
    repo = Repository(db)
    b = validate_bar(bar(o=1.07, h=1.07, low=1.07, c=1.07))
    assert repo.upsert_market_bars([b, b]) == 2
    rows = repo.get_market_bars("FX:EURUSD", "yahoo", "1m")
    assert len(rows) == 1 and rows[0]["quality_flags"] == ["FLAT", "LATENCY_DELAYED"]
    assert rows[0]["currency"] == "USD" and rows[0]["latency"] == "DELAYED" and rows[0]["provider_symbol"] == "EURUSD=X"
    q = MarketQuote("FX:EURUSD", "yahoo", "EURUSD=X", 1.07, T0, T0 + 5, "USD", Latency.DELAYED, 120)
    repo.upsert_market_quote(q)
    repo.upsert_market_quote(replace(q, price=1.08))
    assert db.query("SELECT price FROM market_quotes") == [{"price": 1.08}]
    gaps = detect_gaps([bar(0), bar(5)], get_calendar("FX_24_5"))
    assert repo.record_gaps("FX:EURUSD", "yahoo", "1m", gaps) == 1
    assert repo.record_gaps("FX:EURUSD", "yahoo", "1m", gaps) == 1          # idempotent (natural key)
    stored = repo.list_gaps("FX:EURUSD", "yahoo", "1m")
    assert len(stored) == 1 and stored[0]["kind"] == "MISSING"
