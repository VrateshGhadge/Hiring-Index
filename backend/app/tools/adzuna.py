import asyncio
import json
import logging
import math
from collections import Counter
from copy import deepcopy
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from time import monotonic

import httpx
from tenacity import AsyncRetrying, RetryCallState, retry_if_exception, stop_after_attempt
from tenacity.wait import wait_random_exponential

from app.config import REPO_ROOT, Settings
from app.errors import (
    ProviderBudgetExhausted,
    ProviderError,
    ProviderRateLimited,
    ProviderTimeout,
    UnsupportedLocation,
)
from app.logging import SecretRedactionFilter
from app.models.domain import JobPosting, SearchQuery
from app.services.fx import ECB_RATES

from .providers import ProviderPage, provider_run_id

BASE_URL = "https://api.adzuna.com/v1/api/jobs"
FIXTURES = REPO_ROOT / "backend/tests/fixtures/adzuna"
CURRENCIES = {
    "at": "EUR",
    "au": "AUD",
    "be": "EUR",
    "br": "BRL",
    "ca": "CAD",
    "ch": "CHF",
    "de": "EUR",
    "es": "EUR",
    "fr": "EUR",
    "gb": "GBP",
    "in": "INR",
    "it": "EUR",
    "mx": "MXN",
    "nl": "EUR",
    "nz": "NZD",
    "pl": "PLN",
    "sg": "SGD",
    "us": "USD",
    "za": "ZAR",
}


class PlainText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.hidden is None and tag in {"script", "style"}:
            self.hidden = tag

    def handle_endtag(self, tag: str) -> None:
        if self.hidden == tag:
            self.hidden = None

    def handle_data(self, data: str) -> None:
        if self.hidden is None:
            self.parts.append(data)


def _text(value: object) -> str | None:
    if isinstance(value, str):
        return " ".join(value.split()) or None
    return None


def _object(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _amount(value: object) -> float | None:
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return None
    try:
        amount = float(value)
    except (ValueError, OverflowError):
        return None
    return amount if math.isfinite(amount) else None


def _date(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        date = datetime.fromisoformat(value)
        return date.replace(tzinfo=UTC) if date.tzinfo is None else date.astimezone(UTC)
    except (ValueError, OverflowError):
        return None


def normalise_posting(
    row: object, country: str, max_chars: int, *, fixture: bool = False
) -> JobPosting | None:
    record = _object(row)
    raw_id = record.get("id")
    identifier = str(raw_id) if type(raw_id) is int else _text(raw_id)
    title = _text(record.get("title"))
    if not identifier or not title:
        return None

    location = _object(record.get("location"))
    area = location.get("area")
    parser = PlainText()
    raw_description = record.get("description")
    if isinstance(raw_description, str):
        try:
            parser.feed(raw_description)
            parser.close()
        except (AssertionError, ValueError):
            return None
    description = " ".join(" ".join(parser.parts).split())[:max_chars].rstrip()
    minimum = _amount(record.get("salary_min"))
    maximum = _amount(record.get("salary_max"))
    flags = []
    # A missing bound is one-sided. An unparseable bound invalidates the whole salary.
    if any(
        record.get(field) is not None and amount is None
        for field, amount in (("salary_min", minimum), ("salary_max", maximum))
    ):
        minimum = maximum = None
        flags.append("invalid_salary_bound")
    prediction = _text(str(record.get("salary_is_predicted", "")))
    prediction = prediction.casefold() if prediction else ""
    predicted = prediction in {"1", "true"}
    if prediction not in {"0", "false", "1", "true"} and (
        minimum is not None or maximum is not None
    ):
        flags.append("unknown_prediction_status")
    return JobPosting(
        id=identifier,
        source="adzuna:fixture" if fixture else "adzuna",
        title=title,
        company=_text(_object(record.get("company")).get("display_name")),
        location_text=_text(location.get("display_name")),
        area=[name for item in area if (name := _text(item))] if isinstance(area, list) else [],
        country_code=country.upper(),
        created_at=_date(record.get("created")),
        url=_text(record.get("redirect_url")),
        description=description,
        salary_min=minimum,
        salary_max=maximum,
        salary_is_predicted=predicted,
        salary_flags=flags,
        salary_currency=CURRENCIES[country],
        contract_type=_text(record.get("contract_type")),
        contract_time=_text(record.get("contract_time")),
        category=_text(_object(record.get("category")).get("label")),
    )


def _retry_after(value: str | None) -> float:
    if not value:
        return 0
    value = value.strip()
    if value.isascii() and value.isdecimal():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
        when = when.replace(tzinfo=UTC) if when.tzinfo is None else when
        return max(0, (when - datetime.now(UTC)).total_seconds())
    except (TypeError, OverflowError, ValueError):
        return 0


_BACKOFF = wait_random_exponential(multiplier=0.5, max=8)


def _retry_wait(state: RetryCallState) -> float:
    error = state.outcome.exception() if state.outcome else None
    retry_after = (
        error.details.get("retry_after", 0)
        if isinstance(error, (ProviderRateLimited, ProviderError))
        else 0
    )
    return max(float(retry_after) if isinstance(retry_after, (int, float)) else 0, _BACKOFF(state))


class TokenBucket:
    """One token per second, at most two stored tokens. Debit before every HTTP request."""

    def __init__(self) -> None:
        self.tokens = 2.0
        self.updated = monotonic()
        self.lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self.lock:
            while True:
                now = monotonic()
                self.tokens = min(2, self.tokens + now - self.updated)
                self.updated = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                await asyncio.sleep(1 - self.tokens)


class AdzunaClient:
    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None,
        *,
        live: bool = False,
        max_attempts: int = 4,
        fixture_dir: Path = FIXTURES,
        market_fixtures: bool = False,
    ) -> None:
        self.settings = settings
        self.client = client
        self.live = live and not settings.use_fixtures
        self.max_attempts = min(4, max(1, max_attempts))
        if self.live and client is None:
            raise ValueError("Live Adzuna requires an HTTP client.")
        self.fixture_dir = fixture_dir
        self.market_fixtures = market_fixtures
        self.limiter = TokenBucket()
        self.retry_not_before = 0.0
        self.http_attempts: Counter[str] = Counter()
        self.cache_hits: Counter[str] = Counter()
        self.http_remaining = settings.adzuna_http_budget
        self.cache: dict[tuple, tuple[float, ProviderPage]] = {}
        self.lock = asyncio.Lock()

    async def search(self, query: SearchQuery) -> ProviderPage:
        country = (query.country or "").strip().lower()
        if country not in CURRENCIES:
            raise UnsupportedLocation(
                user_message=f"Choose a supported Adzuna country code: {', '.join(CURRENCIES)}."
            )
        if self.market_fixtures and not self.live:
            # The fixture graph can run on separate event loops for separate threads.
            return self._page(self._fixture(query), country, query)
        key = (
            country,
            query.what.strip().casefold(),
            (query.where or "").strip().casefold(),
            query.max_days_old,
            query.page,
            query.results_per_page,
        )
        # Serialise cache misses so simultaneous duplicate lookups spend one request.
        async with self.lock:
            cached = self.cache.get(key)
            if cached and cached[0] > monotonic():
                self.cache_hits[provider_run_id.get()] += 1
                return deepcopy(cached[1])
            if self.live:
                payload = await self._live_search(query, country)
            else:
                payload = self._fixture(query)
            page = self._page(payload, country, query)
            if len(self.cache) >= 128:
                self.cache.pop(next(iter(self.cache)))
            self.cache[key] = (monotonic() + 300, page)
            return deepcopy(page)

    def _fixture(self, query: SearchQuery) -> dict:
        label = query.what.strip().casefold()
        if label == "synthetic large" or self.market_fixtures:
            source = self.fixture_dir / "large.json"
        elif label in {"empty", "missing salaries", "predicted salaries", "weird fields"}:
            source = self.fixture_dir / (label.replace(" ", "_") + ".json")
        else:
            source = self.fixture_dir / "normal.json"
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
            if self.market_fixtures:
                count = 3 if label == "quantum compiler engineer" else 600
                data = {
                    "count": count,
                    "results": [
                        {
                            **row,
                            "title": query.what,
                            "location": {"display_name": query.where, "area": [query.where]}
                            if query.where
                            else {},
                            "description": "Synthetic job listing for offline search.",
                        }
                        for row in data["results"][:count]
                    ],
                }
            start = (query.page - 1) * query.results_per_page
            rows = data["results"][start : start + query.results_per_page]
            if self.market_fixtures or source.name in {
                "normal.json",
                "large.json",
                "predicted_salaries.json",
            }:
                # The authored fixtures have nominal INR values. Use independent synthetic pay
                # scales for USD/EUR; other fixture currencies use the dated offline table.
                currency = CURRENCIES[(query.country or "").strip().lower()]
                factor = {"INR": 1, "USD": 0.12, "EUR": 0.10}.get(
                    currency,
                    ECB_RATES.get(currency, 1) / ECB_RATES["INR"],
                )
                for row in rows:
                    for key in ("salary_min", "salary_max"):
                        if isinstance(row.get(key), (int, float)):
                            row[key] = round(row[key] * factor)
            return {**data, "results": rows}
        except (OSError, ValueError, TypeError, KeyError):
            raise ProviderError(
                user_message="The offline jobs fixture could not be loaded."
            ) from None

    async def _live_search(self, query: SearchQuery, country: str) -> object:
        if self.http_remaining <= 0:
            raise ProviderBudgetExhausted()
        if self.retry_not_before > monotonic():
            raise ProviderRateLimited()
        app_id, app_key = self.settings.require_adzuna_credentials()
        # HTTPX logs the entire URL at INFO, including query credentials.
        logger = logging.getLogger("httpx")
        redaction = SecretRedactionFilter((app_id, app_key))
        logger.addFilter(redaction)
        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(self.max_attempts),
                retry=retry_if_exception(
                    lambda exc: (
                        isinstance(
                            exc,
                            (
                                ProviderTimeout,
                                ProviderRateLimited,
                                ProviderError,
                            ),
                        )
                        and exc.recoverable
                    )
                ),
                wait=_retry_wait,
                reraise=True,
            ):
                with attempt:
                    await self.limiter.acquire()
                    return await self._fetch(query, country, app_id, app_key)
        finally:
            logger.removeFilter(redaction)
        raise RuntimeError("Adzuna retry loop exited without a result.")

    async def _fetch(self, query: SearchQuery, country: str, app_id: str, app_key: str) -> object:
        assert self.client is not None
        # Debit before dispatch, including retries, timeouts and rejected requests.
        # Live searches share the adapter lock and redirects are disabled.
        if self.http_remaining <= 0:
            raise ProviderBudgetExhausted()
        self.http_remaining -= 1
        self.http_attempts[provider_run_id.get()] += 1
        try:
            response = await self.client.get(
                f"{BASE_URL}/{country}/search/{query.page}",
                params={
                    "what": query.what.strip(),
                    "where": (query.where or "").strip(),
                    "max_days_old": query.max_days_old,
                    "results_per_page": query.results_per_page,
                    "app_id": app_id,
                    "app_key": app_key,
                },
                headers={"Accept": "application/json"},
                timeout=self.settings.http_timeout_s,
                follow_redirects=False,
            )
        except httpx.TimeoutException:
            raise ProviderTimeout() from None
        except httpx.RequestError:
            raise ProviderError(recoverable=False) from None

        status = response.status_code
        if status == 429:
            delay = _retry_after(response.headers.get("Retry-After")) or 1
            self.retry_not_before = monotonic() + delay
            raise ProviderRateLimited(details={"retry_after": delay}, recoverable=delay <= 60)
        if status in (401, 403):
            raise ProviderError(
                user_message="Adzuna rejected the credentials. Check the account and API keys.",
                recoverable=False,
            )
        if status != 200:
            delay = _retry_after(response.headers.get("Retry-After"))
            if 500 <= status < 600:
                self.retry_not_before = monotonic() + delay
            raise ProviderError(
                recoverable=500 <= status < 600 and delay <= 60,
                details={"status": status, "retry_after": delay},
            )

        try:
            return response.json()
        except ValueError:
            raise ProviderError(
                user_message="Adzuna returned an unreadable jobs response."
            ) from None

    def _page(self, payload: object, country: str, query: SearchQuery) -> ProviderPage:
        data = _object(payload)
        rows = data.get("results")
        if not isinstance(rows, list):
            raise ProviderError(user_message="Adzuna returned an incomplete jobs response.")
        postings = [
            posting
            for row in rows
            if (
                posting := normalise_posting(
                    row, country, self.settings.posting_description_max_chars, fixture=not self.live
                )
            )
            is not None
        ]
        warnings = [] if self.live else ["Synthetic fixture data. These are not live listings."]
        skipped = len(rows) - len(postings)
        if skipped:
            warnings.append(f"Skipped {skipped} malformed posting(s).")
        total = data.get("count")
        if type(total) is not int or total < 0:
            total = (query.page - 1) * query.results_per_page + len(rows)
            warnings.append("Total count was unavailable. Pagination was stopped.")
        return ProviderPage(
            postings,
            total,
            query.page,
            bool(rows) and query.page * query.results_per_page < total,
            warnings,
        )
