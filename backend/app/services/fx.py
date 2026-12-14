import math
from dataclasses import dataclass
from datetime import date
from time import monotonic

import httpx

# ECB euro reference rates on 2026-12-11. Used only with a dated fallback annotation.
ECB_DATE = date(2026, 12, 11)
ECB_RATES = {
    "EUR": 1.0,
    "USD": 1.0820,
    "GBP": 0.83505,
    "PLN": 4.4675,
    "CHF": 0.9297,
    "AUD": 1.6561,
    "BRL": 6.2078,
    "CAD": 1.5524,
    "INR": 100.0040,
    "MXN": 21.5423,
    "NZD": 2.0065,
    "SGD": 1.4024,
    "ZAR": 18.9058,
}


@dataclass(frozen=True)
class ExchangeRate:
    base: str
    quote: str
    rate: float
    date: date
    source: str

    def run_note(self) -> str:
        return f"1 {self.base} = {self.rate:.8g} {self.quote} ({self.source}, {self.date})."


def dated_rate(base: str, quote: str) -> ExchangeRate | None:
    if base != quote and base in ECB_RATES and quote in ECB_RATES:
        return ExchangeRate(
            base, quote, ECB_RATES[quote] / ECB_RATES[base], ECB_DATE, "ECB fallback"
        )
    return None


class FxClient:
    def __init__(self, client: httpx.AsyncClient, *, live: bool = False) -> None:
        self.client = client
        self.live = live
        self.cache: dict[tuple[str, str], tuple[float, ExchangeRate]] = {}

    async def rate(self, base: str, quote: str) -> ExchangeRate | None:
        base, quote = base.upper(), quote.upper()
        if base == quote:
            return None  # No conversion is needed.
        if any(
            len(code) != 3 or not code.isascii() or not code.isalpha() for code in (base, quote)
        ):
            return None
        cached = self.cache.get((base, quote))
        if cached and cached[0] > monotonic():
            return cached[1]
        rate = await self._fetch(base, quote) if self.live else None
        rate = rate or dated_rate(base, quote)
        if rate is not None:
            if len(self.cache) >= 64:
                self.cache.pop(next(iter(self.cache)))
            self.cache[(base, quote)] = (monotonic() + 600, rate)
        return rate

    async def _fetch(self, base: str, quote: str) -> ExchangeRate | None:
        try:
            response = await self.client.get(
                f"https://api.frankfurter.dev/v2/rate/{base}/{quote}", follow_redirects=False
            )
            response.raise_for_status()
            payload = response.json()
            if payload["base"] != base or payload["quote"] != quote:
                return None
            rate = float(payload["rate"])
            if rate <= 0 or not math.isfinite(rate):
                return None
            return ExchangeRate(
                base, quote, rate, date.fromisoformat(payload["date"]), "Frankfurter"
            )
        except (httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError):
            return None
