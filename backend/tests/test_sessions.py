"""Session calendars (DST-aware) and gap classification."""
from datetime import datetime, timezone

import pytest

from app.instruments.sessions import classify_gap, get_calendar

M = 60_000


def ms(*a):
    return int(datetime(*a, tzinfo=timezone.utc).timestamp() * 1000)


FX, CME, RTH, CRY = (get_calendar(x) for x in ("FX_24_5", "CME_GLOBEX", "US_EQUITY_RTH", "CRYPTO_24_7"))


def test_crypto_always_open():
    assert CRY.status(ms(2026, 12, 19, 3))["open"]
    assert classify_gap(CRY, ms(2026, 12, 19), ms(2026, 12, 19, 1), M).kind == "MISSING"


def test_fx_weekly_open_close_winter_and_summer():
    # winter (EST, UTC-5): opens Sun 22:00 UTC, closes Fri 22:00 UTC
    assert not FX.status(ms(2026, 12, 20, 21, 59))["open"]
    assert FX.status(ms(2026, 12, 20, 22, 0))["open"]
    assert FX.status(ms(2026, 12, 18, 21, 59))["open"]
    assert not FX.status(ms(2026, 12, 18, 22, 0))["open"]
    # summer (EDT, UTC-4): opens Sun 21:00 UTC
    assert not FX.status(ms(2026, 7, 12, 20, 59))["open"]
    assert FX.status(ms(2026, 7, 12, 21, 0))["open"]
    st = FX.status(ms(2026, 12, 19, 12))
    assert st["reason"] == "weekend" and st["next_open"] == ms(2026, 12, 20, 22)


def test_cme_holiday_schedule_is_unknown_not_invented():
    # MLK day 2027 (Mon): CME really trades part of the day -> must not be EXPECTED_HOLIDAY nor open
    st = CME.status(ms(2027, 1, 18, 15))
    assert st["open"] is None and st["reason"].startswith("schedule unknown") and st["next_close"] is None
    g = classify_gap(CME, ms(2027, 1, 18, 14), ms(2027, 1, 18, 15), M)
    assert g.kind == "UNKNOWN" and g.unknown_bars == 60 and g.expected_bars == 0
    # Christmas 2026 (Fri) and the NYSE early-close day before it: unknown as well
    assert CME.status(ms(2026, 12, 25, 15))["open"] is None
    assert CME.status(ms(2026, 12, 24, 15))["open"] is None
    # the Sunday evening session before a holiday Monday is known; its close is not
    sun = CME.status(ms(2027, 1, 17, 23, 30))
    assert sun["open"] is True and sun["next_close"] is None and sun["schedule_unknown_from"] is not None
    # a gap mixing a known session with an unknown period is UNKNOWN, never MISSING/holiday
    assert classify_gap(CME, ms(2027, 1, 17, 23), ms(2027, 1, 18, 6), M).kind == "UNKNOWN"


def test_cme_never_expected_holiday():
    from app.instruments.holidays import NYSE_EARLY_CLOSES, NYSE_HOLIDAYS
    for d in [*NYSE_HOLIDAYS, *NYSE_EARLY_CLOSES]:
        start = ms(d.year, d.month, d.day, 5)
        g = classify_gap(CME, start, start + 12 * 60 * M, 5 * M)
        assert g.kind != "EXPECTED_HOLIDAY", d


def test_cme_normal_days_unchanged():
    assert CME.status(ms(2026, 12, 16, 15))["open"] is True
    assert classify_gap(CME, ms(2026, 12, 16, 15), ms(2026, 12, 16, 16), M).kind == "MISSING"


def test_cme_daily_break():
    st = CME.status(ms(2026, 12, 16, 22, 30))   # 17:30 ET Wednesday
    assert not st["open"] and st["reason"] == "daily break" and st["next_open"] == ms(2026, 12, 16, 23)
    assert CME.status(ms(2026, 12, 16, 23, 0))["open"]


def test_nyse_hours_holidays_and_early_close():
    assert RTH.status(ms(2026, 12, 16, 14, 30))["open"]          # 09:30 ET
    assert not RTH.status(ms(2026, 12, 16, 14, 29))["open"]
    assert not RTH.status(ms(2026, 12, 16, 21, 0))["open"]       # 16:00 ET
    xmas = RTH.status(ms(2026, 12, 25, 15))
    assert not xmas["open"] and xmas["reason"] == "holiday: Christmas Day"
    assert RTH.status(ms(2026, 12, 24, 17, 59))["open"]           # 12:59 ET early-close day
    assert not RTH.status(ms(2026, 12, 24, 18, 0))["open"]        # 13:00 ET
    assert not RTH.status(ms(2027, 6, 18, 15))["open"]            # Juneteenth observed 2027
    assert RTH.status(ms(2026, 12, 16, 15))["holiday_calendar_covered"]
    assert not RTH.status(ms(2028, 3, 1, 15))["holiday_calendar_covered"]


def test_gap_weekend_fx_is_expected_closed():
    g = classify_gap(FX, ms(2026, 12, 18, 22), ms(2026, 12, 20, 22), M)
    assert g.kind == "EXPECTED_CLOSED" and g.expected_bars == 0 and g.absent_bars == 2880


def test_gap_in_session_is_missing():
    g = classify_gap(FX, ms(2026, 12, 16, 10), ms(2026, 12, 16, 10, 30), M)
    assert g.kind == "MISSING" and g.expected_bars == g.absent_bars == 30


def test_gap_spanning_close_is_partial():
    g = classify_gap(FX, ms(2026, 12, 18, 21, 30), ms(2026, 12, 20, 22), M)
    assert g.kind == "PARTIAL" and g.expected_bars == 30


def test_gap_holiday_is_expected_holiday():
    g = classify_gap(RTH, ms(2026, 12, 25, 14, 30), ms(2026, 12, 25, 21), 5 * M)
    assert g.kind == "EXPECTED_HOLIDAY" and g.holidays == ("Christmas Day",)
    g2 = classify_gap(RTH, ms(2026, 12, 24, 18), ms(2026, 12, 24, 21), 5 * M)
    assert g2.kind == "EXPECTED_HOLIDAY" and g2.holidays == ("early close",)


def test_gap_cme_break_expected():
    assert classify_gap(CME, ms(2026, 12, 16, 22), ms(2026, 12, 16, 23), M).kind == "EXPECTED_CLOSED"


def test_daily_bars_weekend():
    assert classify_gap(RTH, ms(2026, 12, 19), ms(2026, 12, 21), 1440 * M).kind == "EXPECTED_CLOSED"


def test_invalid_gap_rejected():
    with pytest.raises(ValueError):
        classify_gap(FX, 10, 10, M)
