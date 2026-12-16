"""ECB parsing, conversion (never fabricated) and the FX service's persistent request limits."""
import asyncio
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from app.config import FxSettings
from app.database.db import Database
from app.database.repository import Repository
from app.fx.converter import FxConverter
from app.fx.ecb import parse_ecb_csv
from app.fx.models import USDT_ASSUMPTION, FxRate, RateUnavailable
from app.fx.service import (DAILY_REQUEST_CAP, FxService, expected_latest_rate_date, utc_day_bounds)

FIXTURE = (Path(__file__).parent / "fixtures" / "ecb_exr_sample.csv").read_text(encoding="utf-8")
H = 3_600_000


def ms(*a):
    return int(datetime(*a, tzinfo=timezone.utc).timestamp() * 1000)


# ------------------------------------------------------------------ parsing / conversion
def test_parse_ecb_fixture():
    rates = parse_ecb_csv(FIXTURE, 123)
    assert len(rates) == 14 and all(r.base == "EUR" and r.official and r.source == "ECB" for r in rates)
    usd = {r.rate_date: r.rate for r in rates if r.quote == "USD"}
    assert usd == {"2026-12-14": 1.0754, "2026-12-15": 1.0733}


def test_parse_rejects_garbage():
    with pytest.raises(ValueError):
        parse_ecb_csv("a,b\n1,2\n", 1)
    bad = FIXTURE.replace("1.0733", "-5")
    with pytest.raises(ValueError):
        parse_ecb_csv(bad, 1)


CONV = FxConverter(parse_ecb_csv(FIXTURE, 1))


def test_direct_inverse_cross():
    assert CONV.convert(100, "EUR", "USD").result == pytest.approx(107.33)
    inv = CONV.convert(107.33, "USD", "EUR")
    assert inv.method == "inverse" and inv.result == pytest.approx(100)
    cross = CONV.convert(1, "USD", "JPY")
    assert cross.method == "cross_via_EUR" and cross.result == pytest.approx(173.92 / 1.0733)
    assert cross.rate_dates == ("2026-12-15",) and len(cross.legs) == 2
    assert CONV.convert(5, "GBP", "GBP").result == 5


def test_usdt_uses_explicit_assumption():
    c = CONV.convert(1000, "USDT", "EUR")
    assert USDT_ASSUMPTION in c.assumptions and c.result == pytest.approx(1000 / 1.0733)
    assert CONV.convert(1, "EUR", "USD").assumptions == ()


def test_unknown_rate_never_fabricated():
    for a, b in (("EUR", "BRL"), ("USD", "BRL"), ("XAU", "USD")):
        with pytest.raises(RateUnavailable):
            CONV.convert(1, a, b)
    with pytest.raises(RateUnavailable):
        FxConverter([]).convert(1, "EUR", "USD")


def test_cross_with_different_dates_is_reported():
    c = FxConverter([FxRate("EUR", "USD", 1.07, "2026-12-15", "ECB", True, 1),
                     FxRate("EUR", "JPY", 170.0, "2026-12-14", "ECB", True, 1)]).convert(1, "USD", "JPY")
    assert any("different dates" in a for a in c.assumptions)


def test_utc_day_and_expected_date():
    # 23:30 UTC on the 16th is 00:30 on the 17th in Madrid: it still counts for the 16th (UTC)
    assert utc_day_bounds(ms(2026, 12, 16, 23, 30)) == (ms(2026, 12, 16), ms(2026, 12, 17))
    assert utc_day_bounds(ms(2026, 12, 16, 23, 59, 59) + 999)[0] == ms(2026, 12, 16)
    assert utc_day_bounds(ms(2026, 12, 17))[0] == ms(2026, 12, 17)
    assert expected_latest_rate_date(ms(2026, 12, 16, 10)) == "2026-12-15"
    assert expected_latest_rate_date(ms(2026, 12, 16, 16)) == "2026-12-16"
    assert expected_latest_rate_date(ms(2026, 12, 20, 12)) == "2026-12-18"   # Sunday -> Friday
    assert expected_latest_rate_date(ms(2026, 12, 21, 9)) == "2026-12-18"    # Monday morning


def test_ecb_threshold_follows_frankfurt_dst():
    # winter (CET = UTC+1): 16:00 local = 15:00 UTC
    assert expected_latest_rate_date(ms(2026, 12, 16, 14, 59)) == "2026-12-15"
    assert expected_latest_rate_date(ms(2026, 12, 16, 15, 0)) == "2026-12-16"
    # summer (CEST = UTC+2): 16:00 local = 14:00 UTC
    assert expected_latest_rate_date(ms(2026, 7, 15, 13, 59)) == "2026-07-14"
    assert expected_latest_rate_date(ms(2026, 7, 15, 14, 0)) == "2026-07-15"
    # DST switch weekends (29 Mar 2026, 25 Oct 2026): next Monday afternoon behaves correctly
    assert expected_latest_rate_date(ms(2026, 3, 30, 14, 0)) == "2026-03-30"
    assert expected_latest_rate_date(ms(2026, 10, 26, 14, 30)) == "2026-10-23"
    assert expected_latest_rate_date(ms(2026, 10, 26, 15, 0)) == "2026-10-26"


# ------------------------------------------------------------------ service helpers
class Log:
    def __init__(self):
        self.lines = []

    def __getattr__(self, level):
        return lambda cat, msg, details=None: self.lines.append((level, cat, msg))


class Source:
    def __init__(self, mode="fail", rate_date="2026-12-15"):
        self.mode, self.calls, self.rate_date = mode, 0, rate_date

    async def fetch(self, timeout_s):
        self.calls += 1
        await asyncio.sleep(0)
        if self.mode == "fail":
            raise httpx.ConnectError("unreachable")
        if self.mode == "timeout":
            raise httpx.ReadTimeout("slow")
        if self.mode == "http":
            req = httpx.Request("GET", "https://ecb.test")
            raise httpx.HTTPStatusError("503", request=req, response=httpx.Response(503, request=req))
        return [FxRate("EUR", "USD", 1.07, self.rate_date, "ECB", True, 1)]


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.delenv("ORBITAL_FX_AUTOREFRESH", raising=False)


def make(db, clock, source, log=None, settings=None):
    sleeps = []

    async def sleep(s):
        sleeps.append(s)

    svc = FxService(Repository(db), log or Log(), lambda: settings or FxSettings(), source, clock=clock, sleep=sleep)
    svc.sleeps = sleeps
    return svc


def run(coro):
    return asyncio.run(coro)


def log_rows(db):
    return db.query("SELECT * FROM fx_fetch_log ORDER BY attempted_at, attempt")


# ------------------------------------------------------------------ service behaviour
def test_successful_cycle_stores_rates_then_skips(db, enabled):
    src, clk = Source("ok"), Clock(ms(2026, 12, 16, 10))
    svc = make(db, clk, src)
    assert run(svc.tick()) == 24 * 3600
    assert src.calls == 1 and [r["outcome"] for r in log_rows(db)] == ["ok"]
    assert svc.converter().convert(1, "EUR", "USD").result == 1.07
    clk.t += 25 * H     # next day morning: expected date 2026-12-16 is missing -> fetch again
    src.rate_date = "2026-12-16"
    run(svc.tick())
    assert src.calls == 2
    svc2 = make(db, Clock(clk.t + 60_000), src)    # restart: latest business day already stored -> skip
    run(svc2.tick())
    assert src.calls == 2


def test_three_attempts_per_cycle_and_backoff(db, enabled):
    src = Source("fail")
    log = Log()
    svc = make(db, Clock(ms(2026, 12, 16, 10)), src, log)
    res = run(svc.run_cycle())
    assert not res.ok and src.calls == 3 and svc.sleeps == [5.0, 30.0]
    assert [r["outcome"] for r in log_rows(db)] == ["error"] * 3
    assert any(lvl == "error" and "6 h" in m for lvl, _, m in log.lines)


def test_timeout_and_http_status_recorded(db, enabled):
    run(make(db, Clock(ms(2026, 12, 16, 1)), Source("timeout")).run_cycle())
    run(make(db, Clock(ms(2026, 12, 16, 8)), Source("http")).run_cycle())
    rows = log_rows(db)
    assert [r["outcome"] for r in rows] == ["timeout"] * 3 + ["error"] * 3
    assert rows[-1]["http_status"] == 503


def test_last_valid_rate_kept_after_failures(db, enabled):
    t = ms(2026, 12, 16, 10)
    run(make(db, Clock(t), Source("ok")).run_cycle())
    run(make(db, Clock(t + 30 * H), Source("fail")).run_cycle())
    svc = make(db, Clock(t + 31 * H), Source("fail"))
    assert svc.converter().convert(1, "EUR", "USD").rate == 1.07
    assert svc.rates_payload()["rates"][0]["rate_date"] == "2026-12-15"


def test_cooldown_persists_across_restart(tmp_path, enabled):
    p = tmp_path / "o.db"
    t = ms(2026, 12, 16, 3)
    d = Database(p)
    run(make(d, Clock(t), Source("fail")).run_cycle())
    last = max(r["attempted_at"] for r in log_rows(d))
    d.close()
    d = Database(p)                                   # "restart"
    src = Source("fail")
    run(make(d, Clock(last + 1 * H), src).tick())
    assert src.calls == 0
    run(make(d, Clock(last + 6 * H - 1), src).tick())
    assert src.calls == 0
    run(make(d, Clock(last + 6 * H + 1), src).tick())
    assert src.calls == 3
    d.close()


def test_daily_cap_persists_and_resets_at_utc_midnight(tmp_path, enabled):
    p = tmp_path / "o.db"
    d = Database(p)
    base = ms(2026, 12, 16)
    for i in range(DAILY_REQUEST_CAP):     # 12 successful requests today (no cooldown involved)
        d.execute("INSERT INTO fx_fetch_log VALUES (?,?,?,?,NULL,NULL)", (f"c{i}", 1, base + i * H, "ok"))
    d.close()
    d = Database(p)
    src = Source("fail")
    run(make(d, Clock(ms(2026, 12, 16, 23, 59, 59) + 999), src).tick())
    assert src.calls == 0
    run(make(d, Clock(ms(2026, 12, 17)), src).tick())
    assert src.calls == 3
    d.close()


def test_cap_counts_attempt_at_2359_for_that_utc_day(db, enabled):
    for i in range(DAILY_REQUEST_CAP - 1):
        db.execute("INSERT INTO fx_fetch_log VALUES (?,?,?,?,NULL,NULL)", (f"c{i}", 1, ms(2026, 12, 16, 1) + i, "ok"))
    db.execute("INSERT INTO fx_fetch_log VALUES ('late',1,?, 'ok',NULL,NULL)", (ms(2026, 12, 16, 23, 59, 59),))
    src = Source("fail")
    run(make(db, Clock(ms(2026, 12, 16, 23, 59, 59) + 500), src).tick())
    assert src.calls == 0


def test_orphan_pending_counts_and_triggers_pause(db, enabled):
    t = ms(2026, 12, 16, 9)
    db.execute("INSERT INTO fx_fetch_log VALUES ('crashed',1,?,'pending',NULL,NULL)", (t,))
    src = Source("ok")
    svc = make(db, Clock(t + H), src)
    run(svc.tick())
    assert src.calls == 0 and svc.status()["requests_today_utc"] == 1


def test_pending_write_failure_sends_nothing(db, enabled, monkeypatch):
    src = Source("ok")
    svc = make(db, Clock(ms(2026, 12, 16, 10)), src)

    def broken(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(svc.repo, "fx_reserve_attempt", broken)
    run(svc.tick())
    assert src.calls == 0 and svc.safe_mode


@pytest.mark.parametrize("corrupt", ["drop", "outcome", "future", "read_error"])
def test_safe_mode_when_state_unknown_then_resume(db, enabled, monkeypatch, corrupt):
    t = ms(2026, 12, 16, 10)
    log = Log()
    src = Source("ok")
    svc = make(db, Clock(t), src, log)
    if corrupt == "drop":
        db.execute("ALTER TABLE fx_fetch_log RENAME TO fx_fetch_log_x")
    elif corrupt == "outcome":
        db.execute("INSERT INTO fx_fetch_log VALUES ('x',1,?,'weird',NULL,NULL)", (t - H,))
    elif corrupt == "future":
        db.execute("INSERT INTO fx_fetch_log VALUES ('x',1,?,'ok',NULL,NULL)", (t + 10 * 60_000,))
    else:
        monkeypatch.setattr(svc.repo, "fx_log_stats", lambda *a: (_ for _ in ()).throw(OSError("io")))
    assert run(svc.tick()) == 3600 and run(svc.tick()) == 3600
    assert src.calls == 0 and svc.safe_mode
    assert sum(1 for lvl, _, m in log.lines if "SAFE MODE" in m) == 1        # logged once
    # restore a readable state -> resumes
    if corrupt == "drop":
        db.execute("ALTER TABLE fx_fetch_log_x RENAME TO fx_fetch_log")
    elif corrupt in ("outcome", "future"):
        db.execute("DELETE FROM fx_fetch_log WHERE cycle_id='x'")
    else:
        monkeypatch.undo()
        monkeypatch.delenv("ORBITAL_FX_AUTOREFRESH", raising=False)
    run(svc.tick())
    assert not svc.safe_mode and src.calls == 1


def test_disabled_makes_no_requests(db, enabled, monkeypatch):
    src = Source("ok")
    svc = make(db, Clock(ms(2026, 12, 16, 10)), src, settings=FxSettings(auto_refresh=False))
    run(svc.tick())
    assert src.calls == 0
    monkeypatch.setenv("ORBITAL_FX_AUTOREFRESH", "0")
    run(make(db, Clock(ms(2026, 12, 16, 10)), src).tick())
    assert src.calls == 0 and log_rows(db) == []


def test_two_services_same_db_concurrent_cycles(tmp_path, enabled):
    p = tmp_path / "o.db"
    d1, d2 = Database(p), Database(p)
    s1, s2 = Source("fail"), Source("fail")
    t = ms(2026, 12, 16, 1)
    a, b = make(d1, Clock(t), s1), make(d2, Clock(t), s2)

    async def both():
        return await asyncio.gather(a.run_cycle(), b.run_cycle())
    run(both())
    assert s1.calls + s2.calls == 3                  # the second cycle is refused (pending/failed cycle)


def test_two_services_never_exceed_daily_cap(tmp_path, enabled):
    p = tmp_path / "o.db"
    d1, d2 = Database(p), Database(p)
    s1, s2 = Source("fail"), Source("fail")
    t = ms(2026, 12, 16)
    clocks = Clock(t)
    a, b = make(d1, clocks, s1), make(d2, clocks, s2)
    while clocks.t < ms(2026, 12, 17):
        run(a.tick())
        run(b.tick())
        clocks.t += 20 * 60_000
    assert s1.calls + s2.calls <= DAILY_REQUEST_CAP
    day = d1.query_one("SELECT COUNT(*) n FROM fx_fetch_log WHERE attempted_at < ?", (ms(2026, 12, 17),))["n"]
    assert day <= DAILY_REQUEST_CAP
    d1.close()
    d2.close()


def test_start_and_stop_never_raise_or_block(db, enabled):
    class Hang:
        calls = 0

        async def fetch(self, timeout_s):
            Hang.calls += 1
            await asyncio.sleep(3600)

    async def go():
        svc = FxService(Repository(db), Log(), lambda: FxSettings(), Hang())
        await asyncio.wait_for(svc.start(), 0.5)
        await asyncio.sleep(0.05)
        await asyncio.wait_for(svc.stop(), 2)
    run(go())
