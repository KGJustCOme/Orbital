"""FX data models."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

ECB_SOURCE = "ECB"
ECB_ATTRIBUTION = ("Source: European Central Bank (ECB), euro foreign exchange reference rates. "
                   "Rates are published for information purposes only. ORBITAL derives inverse and cross "
                   "rates from them (a modification of the published data).")
USDT_ASSUMPTION = "ASSUMPTION: 1 USDT = 1 USD (stablecoin treated at par; not a market rate)"


class RateUnavailable(LookupError):
    """No trustworthy rate exists for the requested conversion. Rates are never fabricated."""


@dataclass(frozen=True)
class FxRate:
    base: str          # ECB: always EUR
    quote: str
    rate: float        # units of quote per 1 base
    rate_date: str     # ISO date the rate refers to
    source: str
    official: bool
    fetched_at: int

    def to_dict(self) -> dict[str, Any]:
        return {"base": self.base, "quote": self.quote, "rate": self.rate, "rate_date": self.rate_date,
                "source": self.source, "official": self.official, "fetched_at": self.fetched_at}


@dataclass(frozen=True)
class Conversion:
    amount: float
    from_ccy: str
    to_ccy: str
    result: float
    rate: float                                   # effective from->to rate
    method: str                                   # identity | direct | inverse | cross_via_EUR
    legs: tuple[dict[str, Any], ...] = ()
    assumptions: tuple[str, ...] = field(default_factory=tuple)
    rate_dates: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"amount": self.amount, "from": self.from_ccy, "to": self.to_ccy, "result": self.result,
                "rate": self.rate, "method": self.method, "legs": list(self.legs),
                "assumptions": list(self.assumptions), "rate_dates": list(self.rate_dates),
                "informational": True}
