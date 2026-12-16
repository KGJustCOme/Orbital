"""Background refresh of ECB reference rates with persistent, restart-proof request limits.

Limits (hard-coded, derived ONLY from the ``fx_fetch_log`` table, so they survive restarts):
* at most 3 attempts per cycle (1 initial + 2 retries, waits 5 s and 30 s, timeout 10 s each);
* at most 12 requests per UTC calendar day (00:00:00.000-23:59:59.999 UTC, from epoch time);
* after a failed cycle (incl. an orphan 'pending' left by a crash) no new cycle for 6 h;
* no cycle if the rate of the latest ECB business day is already stored;
* one cycle at start-up, then one every 24 h.
Each attempt is recorded as 'pending' BEFORE the request, inside a BEGIN IMMEDIATE transaction
that also re-checks the limits; if that write fails, no request is sent.
If the limit state cannot be determined, the service enters SAFE MODE: no requests at all;
it re-reads the state locally (no network) every hour and resumes only when it is determinable.
The service never blocks start-up or the engine, and never raises out of its task.
"""
from __future__ import annotations

import asyncio
import os
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

import httpx

from ..database.repository import Repository
from .converter import FxConverter
from .models import ECB_ATTRIBUTION, ECB_SOURCE, FxRate

MAX_ATTEMPTS_PER_CYCLE = 3
RETRY_DELAYS_S = (5.0, 30.0)
DAILY_REQUEST_CAP = 12
FAILED_CYCLE_COOLDOWN_MS = 6 * 3_600_000
CYCLE_INTERVAL_S = 24 * 3600.0
SAFE_MODE_RECHECK_S = 3600.0
FUTURE_TOLERANCE_MS = 5 * 60_000
ECB_TZ = ZoneInfo("Europe/Berlin")   # Frankfurt local time: CET in winter, CEST in summer (DST-aware)
ECB_PUBLISH_LOCAL_HOUR = 16          # ECB: rates "usually updated at around 16:00 CET" on working days
DAY_MS = 86_400_000


class FxStateUnknown(RuntimeError):
    """The persistent limit state cannot be determined -> safe mode."""


def utc_day_bounds(now_ms: int) -> tuple[int, int]:
    start = now_ms - now_ms % DAY_MS          # epoch ms are UTC: no local time involved
    return start, start + DAY_MS


def expected_latest_rate_date(now_ms: int) -> str:
    """Latest ECB business day whose rate should already be published: from 16:00 Frankfurt local
    time (15:00 UTC in winter, 14:00 UTC in summer). Weekends skipped; TARGET holidays are not
    modelled (on those days one bounded cycle may find nothing new)."""
    dt = datetime.fromtimestamp(now_ms / 1000, ECB_TZ)
    d = dt.date()
    if not (d.weekday() < 5 and dt.hour >= ECB_PUBLISH_LOCAL_HOUR):
        d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.isoformat()


def evaluate_limits(stats: dict[str, Any], now: int, attempt: int = 1,
                    cycle_id: str | None = None) -> tuple[bool, str | None, int | None]:
    """(allowed, reason, retry_at_ms). Raises FxStateUnknown when the state is not trustworthy."""
    if stats["unknown_outcomes"]:
        raise FxStateUnknown(f"{stats['unknown_outcomes']} fetch-log rows with an unknown outcome")
    if stats["max_attempted_at"] is not None and stats["max_attempted_at"] > now + FUTURE_TOLERANCE_MS:
        raise FxStateUnknown("fetch-log timestamps lie in the future (clock moved back?)")
    if stats["today"] >= DAILY_REQUEST_CAP:
        return False, f"daily cap of {DAILY_REQUEST_CAP} requests (UTC day) reached", utc_day_bounds(now)[1]
    if attempt == 1:
        if stats["last_cycle_id"] is not None and not stats["last_cycle_ok"]:
            until = stats["last_cycle_at"] + FAILED_CYCLE_COOLDOWN_MS
            if now < until:
                return False, "previous cycle failed: 6 h pause", until
    elif stats["last_cycle_id"] != cycle_id:
        return False, "another cycle started meanwhile", None
    return True, None, None


@dataclass
class CycleResult:
    ok: bool
    attempts: int
    reason: str | None = None


class FxService:
    def __init__(self, repo: Repository, log: Any, settings: Callable[[], Any], source: Any,
                 clock: Callable[[], int] | None = None, sleep: Callable[[float], Any] | None = None):
        self.repo, self.log, self._settings, self.source = repo, log, settings, source
        self._clock = clock or (lambda: int(time.time() * 1000))
        self._sleep = sleep or asyncio.sleep
        self._task: asyncio.Task | None = None
        self.safe_mode = False
        self.safe_reason: str | None = None
        self.next_check_at: int | None = None
        self._next_cycle_at = 0
        self._disabled_logged = False

    # ------------------------------------------------------------- config
    def enabled(self) -> bool:
        if os.environ.get("ORBITAL_FX_AUTOREFRESH", "").strip() == "0":
            return False
        try:
            return bool(self._settings().auto_refresh)
        except Exception:
            return False

    def _timeout(self) -> float:
        try:
            return min(float(self._settings().timeout_s), 10.0)
        except Exception:
            return 10.0

    # ------------------------------------------------------------- lifecycle (never raises)
    async def start(self) -> None:
        try:
            if self._task is None or self._task.done():
                self._task = asyncio.create_task(self._run(), name="fx-ecb")
        except Exception as exc:  # pragma: no cover - defensive
            self._log("error", f"FX service could not start: {exc}")

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self._task = None

    async def _run(self) -> None:
        while True:
            try:
                delay = await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # never let the task die silently or hammer the source
                self._log("error", f"FX service error: {type(exc).__name__}: {exc}")
                delay = SAFE_MODE_RECHECK_S
            self.next_check_at = self._clock() + int(delay * 1000)
            await self._sleep(delay)

    # ------------------------------------------------------------- scheduling
    async def tick(self) -> float:
        """One scheduling step; returns seconds until the next step."""
        if not self.enabled():
            if not self._disabled_logged:
                self._log("info", "ECB rate refresh disabled (fx.auto_refresh=false): no requests are made")
                self._disabled_logged = True
            return SAFE_MODE_RECHECK_S
        self._disabled_logged = False
        now = self._clock()
        try:
            day0, day1 = utc_day_bounds(now)
            allowed, reason, retry_at = evaluate_limits(self.repo.fx_log_stats(day0, day1), now)
        except FxStateUnknown as exc:
            self._enter_safe(str(exc))
            return SAFE_MODE_RECHECK_S
        except Exception as exc:
            self._enter_safe(f"fetch log unreadable: {type(exc).__name__}: {exc}")
            return SAFE_MODE_RECHECK_S
        self._leave_safe()
        if not allowed:
            return max(60.0, ((retry_at or now + 3_600_000) - now) / 1000)
        if now < self._next_cycle_at:
            return max(60.0, (self._next_cycle_at - now) / 1000)
        if self.has_latest(now):
            self._next_cycle_at = now + int(CYCLE_INTERVAL_S * 1000)
            return CYCLE_INTERVAL_S
        res = await self.run_cycle()
        if res.ok:
            self._next_cycle_at = self._clock() + int(CYCLE_INTERVAL_S * 1000)
            return CYCLE_INTERVAL_S
        # failed: the next step re-reads the persisted limits (6 h pause / daily cap) to set the wait
        return SAFE_MODE_RECHECK_S if self.safe_mode else 60.0

    def has_latest(self, now: int) -> bool:
        want = expected_latest_rate_date(now)
        rows = self.repo.latest_fx_rates(ECB_SOURCE)
        return bool(rows) and min(r["rate_date"] for r in rows) >= want

    # ------------------------------------------------------------- one cycle
    async def run_cycle(self) -> CycleResult:
        cycle_id = uuid.uuid4().hex
        timeout = self._timeout()
        for attempt in range(1, MAX_ATTEMPTS_PER_CYCLE + 1):
            if attempt > 1:
                await self._sleep(RETRY_DELAYS_S[attempt - 2])
            now = self._clock()
            day0, day1 = utc_day_bounds(now)
            try:
                ok, reason = self.repo.fx_reserve_attempt(
                    cycle_id, attempt, now, day0, day1,
                    lambda st, a=attempt, n=now: evaluate_limits(st, n, a, cycle_id)[:2])
            except FxStateUnknown as exc:
                self._enter_safe(str(exc))
                return CycleResult(False, attempt - 1, str(exc))
            except Exception as exc:
                self._enter_safe(f"cannot record the attempt before sending it: {type(exc).__name__}: {exc}")
                return CycleResult(False, attempt - 1, "fetch log not writable")
            if not ok:
                self._log("warning", f"ECB request not sent: {reason}")
                return CycleResult(False, attempt - 1, reason)
            outcome, status, error = "error", None, None
            try:
                rates: list[FxRate] = await asyncio.wait_for(self.source.fetch(timeout), timeout + 1)
                self.repo.upsert_fx_rates(rates)
                outcome = "ok"
            except (asyncio.TimeoutError, httpx.TimeoutException) as exc:
                outcome, error = "timeout", f"timeout after {timeout:.0f}s ({type(exc).__name__})"
            except httpx.HTTPStatusError as exc:
                status, error = exc.response.status_code, f"HTTP {exc.response.status_code}"
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"[:300]
            try:
                self.repo.fx_finish_attempt(cycle_id, attempt, outcome, status, error)
            except Exception as exc:
                self._enter_safe(f"cannot record the attempt result: {type(exc).__name__}: {exc}")
                return CycleResult(outcome == "ok", attempt, "fetch log not writable")
            if outcome == "ok":
                dates = sorted({r.rate_date for r in rates})
                self._log("info", f"ECB reference rates updated ({len(rates)} observations, latest {dates[-1]})")
                return CycleResult(True, attempt)
            self._log("warning", f"ECB request {attempt}/{MAX_ATTEMPTS_PER_CYCLE} failed: {error}")
        self._log("error", "ECB refresh cycle failed; last valid rates kept; next cycle not before 6 h")
        return CycleResult(False, MAX_ATTEMPTS_PER_CYCLE, "all attempts failed")

    # ------------------------------------------------------------- safe mode / logging
    def _enter_safe(self, reason: str) -> None:
        if not self.safe_mode:
            self._log("error", f"FX SAFE MODE: request limits cannot be determined ({reason}). "
                               "No ECB requests until the state is readable again.")
        self.safe_mode, self.safe_reason = True, reason

    def _leave_safe(self) -> None:
        if self.safe_mode:
            self._log("info", "FX safe mode cleared: request-limit state readable again")
        self.safe_mode, self.safe_reason = False, None

    def _log(self, level: str, msg: str) -> None:
        try:
            getattr(self.log, level)("fx", msg)
        except Exception:
            pass

    # ------------------------------------------------------------- read API
    def converter(self) -> FxConverter:
        rows = self.repo.latest_fx_rates(ECB_SOURCE)
        return FxConverter([FxRate(r["base"], r["quote"], r["rate"], r["rate_date"], r["source"],
                                   bool(r["official"]), r["fetched_at"]) for r in rows])

    def status(self) -> dict[str, Any]:
        now = self._clock()
        out: dict[str, Any] = {"auto_refresh": self.enabled(), "safe_mode": self.safe_mode,
                               "safe_reason": self.safe_reason, "daily_request_cap": DAILY_REQUEST_CAP,
                               "max_attempts_per_cycle": MAX_ATTEMPTS_PER_CYCLE,
                               "failed_cycle_pause_h": FAILED_CYCLE_COOLDOWN_MS // 3_600_000,
                               "day_boundary": "UTC", "next_check_at": self.next_check_at,
                               "expected_latest_rate_date": expected_latest_rate_date(now)}
        try:
            day0, day1 = utc_day_bounds(now)
            st = self.repo.fx_log_stats(day0, day1)
            allowed, reason, retry_at = evaluate_limits(st, now)
            out.update(requests_today_utc=st["today"], requests_allowed_now=allowed, blocked_reason=reason,
                       blocked_until=retry_at, last_cycle_ok=st["last_cycle_ok"], last_cycle_at=st["last_cycle_at"])
        except Exception as exc:
            out.update(requests_allowed_now=False, blocked_reason=f"state not determinable: {exc}")
        return out

    def rates_payload(self) -> dict[str, Any]:
        rows = self.repo.latest_fx_rates(ECB_SOURCE)
        return {"base": "EUR", "source": ECB_SOURCE, "official": True, "informational": True,
                "attribution": ECB_ATTRIBUTION,
                "rates": [{"quote": r["quote"], "rate": r["rate"], "rate_date": r["rate_date"],
                           "fetched_at": r["fetched_at"]} for r in rows],
                "service": self.status()}
