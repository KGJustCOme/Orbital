"""Trading-session calendars and gap classification.

Calendars (all DST-aware through the IANA database shipped by ``tzdata``):
* CRYPTO_24_7   -- always open.
* FX_24_5       -- Sunday 17:00 to Friday 17:00 America/New_York. FX holidays are not modelled.
* CME_GLOBEX    -- Sunday 18:00 to Friday 17:00 ET with a daily 17:00-18:00 break (Mon-Thu)
                   (= CME's published 17:00-16:00 CT; CT and ET change DST on the same dates).
                   CME holiday hours are NOT modelled: on NYSE holidays and early-close days the
                   CME schedule is reported as UNKNOWN (status open=None, gaps kind UNKNOWN);
                   no closure is invented and no trading is assumed.
* US_EQUITY_RTH -- NYSE regular hours 09:30-16:00 ET with official 2026-2027 holidays and early closes.

A gap between received bars is classified as
* EXPECTED_CLOSED  -- every missing bar falls while the market was closed (night, weekend, break);
* EXPECTED_HOLIDAY -- as above, and at least part of it is an exchange holiday / early close;
* MISSING          -- every missing bar should have existed (a real reception gap);
* PARTIAL          -- mixed: some bars expected, some not;
* UNKNOWN          -- at least one absent bar falls in a period whose schedule is not known
                      reliably (e.g. CME on a US holiday): neither "expected" nor "missing".
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from .holidays import NYSE_COVERED_YEARS, NYSE_EARLY_CLOSES, NYSE_HOLIDAYS

NY = ZoneInfo("America/New_York")
UTC = timezone.utc
DAY_MS = 86_400_000

# day plans are lists of (start_minute, end_minute) in local time, 0..1440
Plan = list[tuple[int, int]]


@dataclass
class DayPlan:
    open: Plan
    holiday: Plan = field(default_factory=list)   # normally-open time closed by a holiday/early close
    holiday_name: str | None = None
    covered: bool = True                          # holiday table covers this date
    unknown: Plan = field(default_factory=list)   # normally-open time whose real schedule is unknown


@dataclass(frozen=True)
class Interval:
    start: int  # epoch ms UTC, inclusive
    end: int    # epoch ms UTC, exclusive
    kind: str   # "open" | "holiday" | "unknown"
    label: str | None = None


class SessionCalendar:
    id = "BASE"
    name = ""
    tz: Any = UTC
    holiday_coverage: frozenset[int] | None = None  # None: calendar does not depend on a holiday table

    def day_plan(self, d: date) -> DayPlan:  # pragma: no cover - abstract
        raise NotImplementedError

    # ------------------------------------------------------------- intervals
    def _ms(self, d: date, minute: int) -> int:
        """Epoch ms of local ``d`` + ``minute`` (1440 = next midnight), DST-correct."""
        if minute >= 1440:
            d, minute = d + timedelta(days=1), minute - 1440
        dt = datetime.combine(d, time(minute // 60, minute % 60), tzinfo=self.tz)
        return int(dt.timestamp() * 1000)

    def intervals(self, start_ms: int, end_ms: int) -> list[Interval]:
        """Open and holiday intervals overlapping [start_ms, end_ms), merged and sorted."""
        d0 = datetime.fromtimestamp(start_ms / 1000, self.tz).date() - timedelta(days=1)
        d1 = datetime.fromtimestamp(end_ms / 1000, self.tz).date() + timedelta(days=1)
        raw: list[Interval] = []
        d = d0
        while d <= d1:
            p = self.day_plan(d)
            raw += [Interval(self._ms(d, a), self._ms(d, b), "open") for a, b in p.open]
            raw += [Interval(self._ms(d, a), self._ms(d, b), "holiday", p.holiday_name) for a, b in p.holiday]
            raw += [Interval(self._ms(d, a), self._ms(d, b), "unknown", p.holiday_name) for a, b in p.unknown]
            d += timedelta(days=1)
        raw.sort(key=lambda i: (i.start, i.kind))
        merged: list[Interval] = []
        for iv in raw:
            if merged and merged[-1].kind == iv.kind and merged[-1].end >= iv.start and merged[-1].label == iv.label:
                last = merged[-1]
                merged[-1] = Interval(last.start, max(last.end, iv.end), last.kind, last.label)
            else:
                merged.append(iv)
        return [i for i in merged if i.end > start_ms and i.start < end_ms]

    def covered(self, at_ms: int) -> bool:
        if self.holiday_coverage is None:
            return True
        return datetime.fromtimestamp(at_ms / 1000, self.tz).year in self.holiday_coverage

    # ------------------------------------------------------------- status
    def status(self, at_ms: int) -> dict[str, Any]:
        ivs = self.intervals(at_ms - DAY_MS, at_ms + 15 * DAY_MS)
        opens = [i for i in ivs if i.kind == "open"]
        cur = next((i for i in opens if i.start <= at_ms < i.end), None)
        local = datetime.fromtimestamp(at_ms / 1000, self.tz)
        unknowns = [i for i in ivs if i.kind == "unknown"]
        unk = next((i for i in unknowns if i.start <= at_ms < i.end), None)
        is_open: bool | None = cur is not None
        if unk:
            is_open, reason = None, f"schedule unknown: {unk.label}"
        elif cur:
            reason = "open"
        else:
            hol = next((i for i in ivs if i.kind == "holiday" and i.start <= at_ms < i.end), None)
            if hol:
                reason = f"holiday: {hol.label}"
            elif local.weekday() >= 5 or (local.weekday() == 4 and local.hour >= 17):
                reason = "weekend"
            else:
                reason = self._closed_reason(local)
        nxt_open = next((i.start for i in opens if i.start > at_ms), None)
        nxt_close = cur.end if cur else next((i.end for i in opens if i.start > at_ms), None)
        # never present the start of an unknown period as a known close/open
        unknown_from = next((i.start for i in unknowns if i.start >= at_ms and
                             (nxt_close is None or i.start <= nxt_close)), None)
        if unk or (unknown_from is not None and nxt_close is not None and unknown_from == nxt_close):
            nxt_close = None
        return {"id": self.id, "name": self.name, "timezone": str(self.tz), "open": is_open,
                "reason": reason, "next_open": nxt_open, "next_close": nxt_close,
                "schedule_unknown_from": unk.start if unk else unknown_from,
                "local_time": local.isoformat(), "holiday_calendar_covered": self.covered(at_ms),
                "holiday_coverage_years": sorted(self.holiday_coverage) if self.holiday_coverage else None}

    def _closed_reason(self, local: datetime) -> str:
        return "outside trading hours"


class Crypto247(SessionCalendar):
    id, name, tz = "CRYPTO_24_7", "Crypto 24/7", UTC

    def day_plan(self, d: date) -> DayPlan:
        return DayPlan(open=[(0, 1440)])


class Fx245(SessionCalendar):
    id, name, tz = "FX_24_5", "Forex 24/5 (Sun 17:00 - Fri 17:00 New York)", NY

    def day_plan(self, d: date) -> DayPlan:
        wd = d.weekday()
        return DayPlan(open={6: [(1020, 1440)], 4: [(0, 1020)], 5: []}.get(wd, [(0, 1440)]))


class CmeGlobex(SessionCalendar):
    id, name, tz = "CME_GLOBEX", "CME Globex (Sun 18:00 - Fri 17:00 ET, daily 17-18 break)", NY
    holiday_coverage = NYSE_COVERED_YEARS

    def day_plan(self, d: date) -> DayPlan:
        wd = d.weekday()
        plan = {6: [(1080, 1440)], 4: [(0, 1020)], 5: []}.get(wd, [(0, 1020), (1080, 1440)])
        name = NYSE_HOLIDAYS.get(d) or ("NYSE early close" if d in NYSE_EARLY_CLOSES else None)
        if name and wd < 5:
            # CME holiday hours (early halts, partial sessions, re-open times) are not modelled:
            # the whole normally-open time of that day is UNKNOWN, never assumed closed or open.
            return DayPlan(open=[], unknown=plan, holiday_name=f"{name} - CME holiday hours not modelled")
        return DayPlan(open=plan, covered=d.year in NYSE_COVERED_YEARS)

    def _closed_reason(self, local: datetime) -> str:
        return "daily break" if local.weekday() < 4 and local.hour == 17 else "outside trading hours"


class UsEquityRth(SessionCalendar):
    id, name, tz = "US_EQUITY_RTH", "US equities regular hours (NYSE 09:30-16:00 ET)", NY
    holiday_coverage = NYSE_COVERED_YEARS

    def day_plan(self, d: date) -> DayPlan:
        if d.weekday() >= 5:
            return DayPlan(open=[])
        if d in NYSE_HOLIDAYS:
            return DayPlan(open=[], holiday=[(570, 960)], holiday_name=NYSE_HOLIDAYS[d])
        if d in NYSE_EARLY_CLOSES:
            c = NYSE_EARLY_CLOSES[d]
            m = c.hour * 60 + c.minute
            return DayPlan(open=[(570, m)], holiday=[(m, 960)], holiday_name="early close")
        return DayPlan(open=[(570, 960)], covered=d.year in NYSE_COVERED_YEARS)


CALENDARS: dict[str, SessionCalendar] = {c.id: c for c in (Crypto247(), Fx245(), CmeGlobex(), UsEquityRth())}


def get_calendar(session_id: str) -> SessionCalendar:
    try:
        return CALENDARS[session_id]
    except KeyError:
        raise KeyError(f"unknown session calendar '{session_id}'") from None


# ------------------------------------------------------------------ gaps
@dataclass(frozen=True)
class GapClassification:
    kind: str                 # EXPECTED_CLOSED | EXPECTED_HOLIDAY | MISSING | PARTIAL | UNKNOWN
    gap_start: int            # open time of the first absent bar (ms)
    gap_end: int              # open time of the next received bar (ms, exclusive)
    absent_bars: int
    expected_bars: int        # absent bars that fall in session -> really missing
    holidays: tuple[str, ...] = ()
    calendar_covered: bool = True
    unknown_bars: int = 0     # absent bars in a period whose schedule is unknown

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "gap_start": self.gap_start, "gap_end": self.gap_end,
                "absent_bars": self.absent_bars, "expected_bars": self.expected_bars,
                "unknown_bars": self.unknown_bars, "holidays": list(self.holidays),
                "calendar_covered": self.calendar_covered}


def _overlaps(ivs: list[Interval], starts: list[int], a: int, b: int) -> Interval | None:
    i = bisect_right(starts, a) - 1
    for j in (i, i + 1):
        if 0 <= j < len(ivs) and ivs[j].start < b and ivs[j].end > a:
            return ivs[j]
    # intervals may be short relative to the bar (e.g. 1d bars): fall back to a range scan
    for iv in ivs[max(0, i):]:
        if iv.start >= b:
            break
        if iv.end > a:
            return iv
    return None


def classify_gap(cal: SessionCalendar, gap_start: int, gap_end: int, tf_ms: int) -> GapClassification:
    if gap_end <= gap_start or tf_ms <= 0:
        raise ValueError("invalid gap bounds")
    ivs = cal.intervals(gap_start, gap_end + tf_ms)
    opens = [i for i in ivs if i.kind == "open"]
    hols = [i for i in ivs if i.kind == "holiday"]
    unks = [i for i in ivs if i.kind == "unknown"]
    os_, hs, us = [i.start for i in opens], [i.start for i in hols], [i.start for i in unks]
    absent = expected = unknown = 0
    names: set[str] = set()
    covered = True
    t = gap_start
    while t < gap_end:
        absent += 1
        if _overlaps(opens, os_, t, t + tf_ms):
            expected += 1
            covered = covered and cal.covered(t)
        elif _overlaps(unks, us, t, t + tf_ms):
            unknown += 1
        else:
            h = _overlaps(hols, hs, t, t + tf_ms)
            if h and h.label:
                names.add(h.label)
        t += tf_ms
    if unknown:
        kind = "UNKNOWN"
    elif expected == 0:
        kind = "EXPECTED_HOLIDAY" if names else "EXPECTED_CLOSED"
    elif expected == absent:
        kind = "MISSING"
    else:
        kind = "PARTIAL"
    return GapClassification(kind, gap_start, gap_end, absent, expected, tuple(sorted(names)), covered, unknown)
