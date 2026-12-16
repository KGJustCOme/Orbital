"""Instrument, provider-listing and data-quality models.

Two independent axes describe an instrument:
* ``asset_class`` -- *what is traded* (a spot FX pair, a cash index, a futures contract, ...);
* ``underlying``  -- *what it tracks* (EURUSD, XAU, NDX, ...).
So COMEX gold futures (FUTURE, XAU) and a Binance gold perpetual (CRYPTO_DERIVATIVE, XAU)
are never confused with spot gold (METAL_SPOT, XAU).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class AssetClass(str, Enum):
    FOREX = "FOREX"                          # spot / OTC currency pair
    INDEX_CASH = "INDEX_CASH"                # cash index level (not tradable itself)
    FUTURE = "FUTURE"                        # exchange-traded futures contract
    METAL_SPOT = "METAL_SPOT"                # spot precious metal
    CRYPTO_SPOT = "CRYPTO_SPOT"              # crypto spot pair
    CRYPTO_DERIVATIVE = "CRYPTO_DERIVATIVE"  # perpetual/futures listed on a crypto venue


class Latency(str, Enum):
    REALTIME = "REALTIME"
    DELAYED = "DELAYED"
    END_OF_DAY = "END_OF_DAY"
    UNKNOWN = "UNKNOWN"


class LicenseStatus(str, Enum):
    PERMITTED = "permitted"                    # terms confirmed to allow the intended use
    UNCLEAR_PUBLIC_API = "unclear_public_api"  # public API, no explicit clause found
    RESTRICTED = "restricted"                  # terms appear to prohibit the intended use
    UNKNOWN = "unknown"                        # not reviewed


@dataclass(frozen=True)
class DataQuality:
    latency: Latency
    delay_seconds: int | None = None            # measured/declared delay; None if unknown
    official: bool = False                      # published by the venue/administrator itself
    proxy_for: str | None = None                # underlying this listing only approximates
    range_unreliable_timeframes: frozenset[str] = frozenset()  # e.g. flat 1m bars -> no range metrics
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"latency": self.latency.value, "delay_seconds": self.delay_seconds, "official": self.official,
                "proxy_for": self.proxy_for,
                "range_unreliable_timeframes": sorted(self.range_unreliable_timeframes), "notes": self.notes}


@dataclass(frozen=True)
class ProviderListing:
    provider: str
    provider_symbol: str
    license_status: LicenseStatus
    implemented: bool                            # ORBITAL has working code for this provider
    verified: bool                               # checked live (see evidence)
    quality: DataQuality
    license_note: str = ""
    evidence: str = ""                           # where/when it was verified

    def to_dict(self) -> dict[str, Any]:
        return {"provider": self.provider, "provider_symbol": self.provider_symbol,
                "license_status": self.license_status.value, "license_note": self.license_note,
                "implemented": self.implemented, "verified": self.verified, "evidence": self.evidence,
                "quality": self.quality.to_dict()}


@dataclass(frozen=True)
class Instrument:
    id: str                                      # e.g. FX:EURUSD, FUT:GC, CRY:BTCUSDT
    name: str
    asset_class: AssetClass
    underlying: str
    quote_ccy: str
    session_id: str
    price_decimals: int
    base_ccy: str | None = None
    pip_size: float | None = None
    v1_symbol: str | None = None                 # BASE/QUOTE symbol used by the v1 crypto engine
    notes: str = ""
    listings: tuple[ProviderListing, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "asset_class": self.asset_class.value,
                "underlying": self.underlying, "base_ccy": self.base_ccy, "quote_ccy": self.quote_ccy,
                "session_id": self.session_id, "price_decimals": self.price_decimals, "pip_size": self.pip_size,
                "v1_symbol": self.v1_symbol, "notes": self.notes,
                "listings": [lst.to_dict() for lst in self.listings]}
