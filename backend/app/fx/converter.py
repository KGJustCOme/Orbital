"""Currency converter over EUR-based reference rates.

Order: identity -> direct -> inverse -> cross via EUR. USDT is mapped to USD only as an
explicit, reported ASSUMPTION. Missing rates raise ``RateUnavailable``; nothing is invented.
"""
from __future__ import annotations

from .models import USDT_ASSUMPTION, Conversion, FxRate, RateUnavailable

STABLE_AS_USD = {"USDT"}


class FxConverter:
    def __init__(self, rates: list[FxRate]):
        self._rates: dict[tuple[str, str], FxRate] = {}
        for r in rates:  # keep the latest date per pair
            k = (r.base, r.quote)
            if k not in self._rates or r.rate_date > self._rates[k].rate_date:
                self._rates[k] = r

    def _leg(self, a: str, b: str) -> tuple[float, dict]:
        if (a, b) in self._rates:
            r = self._rates[(a, b)]
            return r.rate, {**r.to_dict(), "direction": "direct"}
        if (b, a) in self._rates:
            r = self._rates[(b, a)]
            return 1.0 / r.rate, {**r.to_dict(), "direction": "inverse"}
        raise RateUnavailable(f"no reference rate for {a}/{b}")

    def convert(self, amount: float, from_ccy: str, to_ccy: str) -> Conversion:
        f, t = from_ccy.upper(), to_ccy.upper()
        assumptions: list[str] = []
        ef = "USD" if f in STABLE_AS_USD else f
        et = "USD" if t in STABLE_AS_USD else t
        if ef != f or et != t:
            assumptions.append(USDT_ASSUMPTION)
        if ef == et:
            return Conversion(amount, f, t, amount, 1.0, "identity", (), tuple(assumptions))
        try:
            rate, leg = self._leg(ef, et)
            return Conversion(amount, f, t, amount * rate, rate, leg["direction"], (leg,), tuple(assumptions),
                              (leg["rate_date"],))
        except RateUnavailable:
            pass
        if "EUR" in (ef, et):
            raise RateUnavailable(f"no reference rate for {ef}/{et}")
        r1, l1 = self._leg(ef, "EUR")
        r2, l2 = self._leg("EUR", et)
        rate = r1 * r2
        dates = tuple(sorted({l1["rate_date"], l2["rate_date"]}))
        if len(dates) > 1:
            assumptions.append(f"cross rate combines different dates: {', '.join(dates)}")
        return Conversion(amount, f, t, amount * rate, rate, "cross_via_EUR", (l1, l2), tuple(assumptions), dates)
