"""Instrument registry: static catalog + crypto symbols the v1 engine is configured to monitor."""
from __future__ import annotations

from typing import Any

from .availability import engine_snapshot, engine_view, listing_reasons, registered_providers
from .catalog import CATALOG_VERSION, build_catalog, crypto_instrument_for
from .models import Instrument


class InstrumentRegistry:
    def __init__(self, instruments: tuple[Instrument, ...] | None = None):
        self._static = instruments if instruments is not None else build_catalog()
        ids = [i.id for i in self._static]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate instrument id in catalog")

    def instruments(self, v1_symbols: list[str] | None = None) -> list[Instrument]:
        out = list(self._static)
        known = {i.v1_symbol for i in out if i.v1_symbol}
        for s in v1_symbols or []:
            if s not in known and "/" in s:
                out.append(crypto_instrument_for(s))
                known.add(s)
        return out

    def get(self, instrument_id: str, v1_symbols: list[str] | None = None) -> Instrument | None:
        return next((i for i in self.instruments(v1_symbols) if i.id == instrument_id), None)

    def describe(self, settings: Any, core: Any | None, now_ms: int) -> dict[str, Any]:
        """Full catalog (never filtered) with availability, licence and live-data state per listing."""
        try:
            v1_symbols = list(settings.market.symbols)
        except Exception:
            v1_symbols = []
        registered = registered_providers(settings)
        snap = engine_snapshot(core) if core is not None else {"known": False, "reason": "no engine"}
        items = []
        for inst in self.instruments(v1_symbols):
            listings = []
            for lst in inst.listings:
                reasons = listing_reasons(lst, registered)
                in_use, data_now = engine_view(inst, lst, snap, now_ms)
                listings.append({**lst.to_dict(), "registered": lst.provider in registered,
                                 "available": not reasons, "unavailable_reasons": reasons,
                                 "in_use_by_v1_engine": in_use, "data_now": data_now})
            if not inst.listings:
                inst_reasons = [{"code": "no_source", "message": "No verified free data source"}]
            else:
                inst_reasons = [] if any(x["available"] for x in listings) else [
                    {"code": "no_available_listing", "message": "No listing meets all availability conditions"}]
            d = inst.to_dict()
            d.update(listings=listings, available=not inst_reasons, unavailable_reasons=inst_reasons)
            items.append(d)
        return {"catalog_version": CATALOG_VERSION, "generated_at": now_ms,
                "availability_rule": "implemented AND verified AND registered AND license_status == permitted",
                "engine": {k: snap[k] for k in ("known", "running", "state", "reason") if k in snap},
                "instruments": items}
