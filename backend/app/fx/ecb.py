"""ECB Data Portal client for euro reference rates (official, free reuse with attribution)."""
from __future__ import annotations

import csv
import io
import math
import time
from typing import Protocol

import httpx

from .models import ECB_SOURCE, FxRate

ECB_CURRENCIES = ("USD", "GBP", "JPY", "CHF", "AUD", "CAD", "NZD")
ECB_URL = "https://data-api.ecb.europa.eu/service/data/EXR/D.{ccys}.EUR.SP00.A"
USER_AGENT = "ORBITAL/1.0 (educational simulation)"


class FxSource(Protocol):
    async def fetch(self, timeout_s: float) -> list[FxRate]: ...


def parse_ecb_csv(text: str, fetched_at: int) -> list[FxRate]:
    """Parse the ECB SDMX 'csvdata' format. Malformed rows are rejected, never guessed."""
    reader = csv.DictReader(io.StringIO(text))
    need = {"CURRENCY", "CURRENCY_DENOM", "TIME_PERIOD", "OBS_VALUE"}
    if not reader.fieldnames or not need.issubset(reader.fieldnames):
        raise ValueError("unexpected ECB CSV header")
    out: list[FxRate] = []
    for row in reader:
        if row.get("FREQ", "D") != "D" or row["CURRENCY_DENOM"] != "EUR" or not row["OBS_VALUE"]:
            continue
        value = float(row["OBS_VALUE"])
        ccy, day = row["CURRENCY"].strip().upper(), row["TIME_PERIOD"].strip()
        if not (math.isfinite(value) and value > 0 and len(ccy) == 3 and ccy.isalpha() and len(day) == 10):
            raise ValueError(f"invalid ECB observation {ccy} {day} {row['OBS_VALUE']!r}")
        out.append(FxRate("EUR", ccy, value, day, ECB_SOURCE, True, fetched_at))
    if not out:
        raise ValueError("ECB response contained no observations")
    return out


class EcbSource:
    def __init__(self, currencies: tuple[str, ...] = ECB_CURRENCIES, observations: int = 5, clock=None):
        self.url = ECB_URL.format(ccys="+".join(currencies))
        self.observations = observations
        self._clock = clock or (lambda: int(time.time() * 1000))

    async def fetch(self, timeout_s: float) -> list[FxRate]:
        async with httpx.AsyncClient(timeout=timeout_s, headers={"User-Agent": USER_AGENT}) as client:
            r = await client.get(self.url, params={"lastNObservations": str(self.observations),
                                                   "format": "csvdata"})
            r.raise_for_status()
            return parse_ecb_csv(r.text, self._clock())
