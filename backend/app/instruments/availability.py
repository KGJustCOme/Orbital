"""Availability rules and the read-only view of the v1 engine.

A listing is AVAILABLE only if ALL hold:
  1. implemented   -- ORBITAL has code for the provider;
  2. verified      -- the source was checked live;
  3. registered    -- the provider is registered/configured at runtime;
  4. licence       -- ``license_status == permitted``. ``unclear_public_api`` is NOT an authorisation.
Every failing condition is reported, not just the first.

``in_use_by_v1_engine`` and ``data_now`` are read from existing engine state without calling
anything that writes; when it cannot be read safely they are ``None`` (unknown) with a reason.
The availability verdict is informational: it does not change how the v1 engine operates.
"""
from __future__ import annotations

from typing import Any

from .models import Instrument, LicenseStatus, ProviderListing

V1_PROVIDERS = frozenset({"binance", "okx"})   # providers implemented by the v1 market-data service


def registered_providers(settings: Any) -> frozenset[str]:
    """Providers registered at runtime: v1 providers enabled in the market settings."""
    try:
        configured = {str(p).lower() for p in settings.market.providers}
    except Exception:
        return frozenset()
    return frozenset(configured & V1_PROVIDERS)


def listing_reasons(listing: ProviderListing, registered: frozenset[str]) -> list[dict[str, str]]:
    reasons: list[dict[str, str]] = []
    if not listing.implemented:
        reasons.append({"code": "not_implemented", "message": f"Provider '{listing.provider}' is not implemented"})
    if not listing.verified:
        reasons.append({"code": "not_verified", "message": "Source not verified live"})
    if listing.provider not in registered:
        reasons.append({"code": "provider_not_registered",
                        "message": f"Provider '{listing.provider}' is not registered at runtime"})
    if listing.license_status is not LicenseStatus.PERMITTED:
        msg = {LicenseStatus.RESTRICTED: "Licence restricted: the provider's terms appear to prohibit this use",
               LicenseStatus.UNCLEAR_PUBLIC_API: "Licence not confirmed (public API without an explicit clause)",
               LicenseStatus.UNKNOWN: "Licence not reviewed"}[listing.license_status]
        reasons.append({"code": f"license_{listing.license_status.value}", "message": msg})
    return reasons


def is_available(listing: ProviderListing, registered: frozenset[str]) -> bool:
    return not listing_reasons(listing, registered)


# ------------------------------------------------------------------ engine (read-only)
def _unknown(reason: str) -> tuple[None, dict[str, Any]]:
    return None, {"has_data": None, "reason": reason}


def engine_snapshot(core: Any) -> dict[str, Any]:
    """Copy the pieces of v1 engine state we need, without calling anything that writes."""
    try:
        state = core.state
        if state in ("starting", "stopping"):
            return {"known": False, "reason": f"engine is {state}"}
        market = core.market
        if state == "stopped" or market is None:
            if state in ("running", "paused"):
                return {"known": False, "reason": "engine running without market service"}
            return {"known": True, "running": False, "reason": "engine stopped"}
        if state not in ("running", "paused"):
            return {"known": False, "reason": f"unexpected engine state '{state}'"}
        return {"known": True, "running": True, "state": state,
                "symbols": list(market.symbols), "unavailable": dict(market.unavailable),
                "tickers": dict(market.tickers),
                "stale_after_s": float(core.settings.market.stale_after_seconds)}
    except Exception as exc:  # never let a read failure leak: report unknown
        return {"known": False, "reason": f"engine state unreadable: {type(exc).__name__}"}


def engine_view(instrument: Instrument, listing: ProviderListing, snap: dict[str, Any],
                now_ms: int) -> tuple[bool | None, dict[str, Any]]:
    """(in_use_by_v1_engine, data_now) for one listing."""
    try:
        if instrument.v1_symbol is None:
            return False, {"has_data": False, "reason": "no implemented provider for this instrument"}
        if not snap.get("known"):
            return _unknown(snap.get("reason", "unknown"))
        if not snap["running"]:
            return False, {"has_data": False, "reason": snap.get("reason", "engine stopped")}
        sym = instrument.v1_symbol
        if sym not in snap["symbols"]:
            return False, {"has_data": False, "reason": "not monitored by the v1 engine"}
        if sym in snap["unavailable"]:
            return False, {"has_data": False, "reason": f"v1 engine: {snap['unavailable'][sym]}"}
        t = snap["tickers"].get(sym)
        if t is None:
            return True, {"has_data": False, "reason": "no ticker received yet"}
        if t.source != listing.provider:
            return True, {"has_data": False, "reason": f"engine data comes from {t.source}"}
        age = (now_ms - int(t.received_at)) / 1000
        return True, {"has_data": True, "source": t.source, "as_of": int(t.received_at),
                      "age_s": round(age, 3), "fresh": age <= snap["stale_after_s"], "reason": None}
    except Exception as exc:
        return _unknown(f"engine state unreadable: {type(exc).__name__}")
