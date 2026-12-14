import asyncio
import json
import logging
from datetime import UTC

import httpx
import pytest
import respx
from langchain_core.messages import ToolMessage
from pydantic import SecretStr

from app.config import Settings
from app.errors import ProviderError, ProviderRateLimited, UnsupportedLocation
from app.models.domain import JobPosting, SearchQuery
from app.tools.adzuna import BASE_URL, FIXTURES, AdzunaClient, normalise_posting
from app.tools.providers import ProviderRouter
from app.tools.search import make_search_jobs

URL = f"{BASE_URL}/in/search/1"
QUERY = SearchQuery(what="Data Analyst", where="Bangalore", country="in")


def payload(name: str = "normal"):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def config() -> Settings:
    # Deliberately fake credentials. Mock HTTP rejects all unmatched requests.
    return Settings(
        _env_file=None,
        use_fixtures=False,
        adzuna_http_budget=8,
        fallback_provider="none",
        adzuna_app_id=SecretStr("mock-app-id"),
        adzuna_app_key=SecretStr("mock-secret-key"),
    )


@pytest.mark.asyncio
async def test_fixtures_and_cache_without_http():
    async with httpx.AsyncClient() as client:
        with respx.mock(assert_all_called=False) as mock:
            provider = AdzunaClient(config(), client)
            first, second = await asyncio.gather(provider.search(QUERY), provider.search(QUERY))
            assert len(first.postings) == len(second.postings) == 50
            assert first.postings[0].source == "adzuna:fixture"
            assert "Synthetic fixture" in first.warnings[0]
            first.postings.clear()
            assert len((await provider.search(QUERY)).postings) == 50
            assert not mock.calls
            assert not (await provider.search(QUERY.model_copy(update={"what": "empty"}))).postings

    async with httpx.AsyncClient() as client:
        provider = AdzunaClient(config(), client)
        result = await provider.search(QUERY.model_copy(update={"what": "weird fields"}))
        assert len(result.postings) == 1
        assert result.postings[0].description == "SQL & reports"
        assert result.postings[0].salary_min is None
        assert result.postings[0].salary_max is None
        assert result.postings[0].created_at is None
        assert result.warnings[1].startswith("Skipped 2")


@pytest.mark.asyncio
async def test_large_fixture_paginates():
    async with httpx.AsyncClient() as client:
        provider = AdzunaClient(config(), client)
        pages = [
            await provider.search(
                QUERY.model_copy(update={"what": "synthetic large", "page": index})
            )
            for index in range(1, 13)
        ]
    assert len({posting.id for page in pages for posting in page.postings}) == 600
    assert pages[0].has_more
    assert not pages[-1].has_more


@pytest.mark.asyncio
async def test_rate_limit_wait_then_success(monkeypatch):
    waits = []

    async def record_sleep(delay):
        waits.append(delay)

    monkeypatch.setattr(asyncio, "sleep", record_sleep)
    with respx.mock:
        rate_limit = payload("rate_limited")
        route = respx.get(URL).mock(
            side_effect=[
                httpx.Response(rate_limit["status"], headers=rate_limit["headers"]),
                httpx.Response(200, json=payload()),
            ]
        )
        async with httpx.AsyncClient() as client:
            provider = AdzunaClient(config(), client, live=True)
            page = await provider.search(QUERY)
            cached = await provider.search(QUERY)
    assert route.call_count == 2
    assert waits == [2]
    assert page == cached
    assert page.postings[0].created_at.tzinfo is UTC
    assert page.postings[0].salary_currency == "INR"
    assert route.calls[0].request.url.params["results_per_page"] == "50"


@pytest.mark.asyncio
async def test_timeout_then_success(monkeypatch):
    async def no_delay(_):
        return None

    monkeypatch.setattr(asyncio, "sleep", no_delay)
    assert payload("timeout")["error"] == "timeout"
    with respx.mock:
        route = respx.get(URL).mock(
            side_effect=[
                httpx.ReadTimeout("mocked timeout"),
                httpx.Response(200, json=payload()),
            ]
        )
        async with httpx.AsyncClient() as client:
            await AdzunaClient(config(), client, live=True).search(QUERY)
    assert route.call_count == 2


@pytest.mark.asyncio
async def test_long_retry_after_blocks_additional_calls():
    with respx.mock:
        route = respx.get(URL).respond(429, headers={"Retry-After": "120"})
        async with httpx.AsyncClient() as client:
            provider = AdzunaClient(config(), client, live=True)
            with pytest.raises(ProviderRateLimited):
                await provider.search(QUERY)
            with pytest.raises(ProviderRateLimited):
                await provider.search(QUERY.model_copy(update={"what": "Other title"}))
    assert route.call_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("status, attempts", [(500, 4), (403, 1), (400, 1)])
async def test_exhaustion_and_bad_key_are_safe(status, attempts, monkeypatch, caplog):
    async def no_delay(_):
        return None

    monkeypatch.setattr(asyncio, "sleep", no_delay)
    monkeypatch.setattr("app.tools.adzuna.TokenBucket.acquire", lambda self: no_delay(0))
    caplog.set_level(logging.INFO, logger="httpx")
    with respx.mock:
        route = respx.get(URL).respond(status, text="mock-secret-key")
        async with httpx.AsyncClient() as client:
            router = ProviderRouter(AdzunaClient(config(), client, live=True))
            with pytest.raises(ProviderError) as exc:
                await router.search(QUERY)
    assert route.call_count == attempts
    assert "mock-secret-key" not in str(exc.value)
    assert "mock-secret-key" not in caplog.text


@pytest.mark.asyncio
async def test_unsupported_country_and_fixture_mode_guard():
    with respx.mock(assert_all_called=False) as mock:
        async with httpx.AsyncClient() as client:
            provider = AdzunaClient(Settings(_env_file=None, use_fixtures=True), client, live=True)
            with pytest.raises(UnsupportedLocation, match="in.*us"):
                await provider.search(QUERY.model_copy(update={"country": "zz"}))
            assert len((await provider.search(QUERY)).postings) == 50
        assert not mock.calls


def test_maps_paid_and_predicted_results():
    row = payload("predicted_salaries")["results"][0]
    posting = normalise_posting(row, "us", 12)
    assert isinstance(posting, JobPosting)
    assert posting.salary_is_predicted
    assert posting.salary_currency == "USD"
    assert len(posting.description) <= 12

    del row["salary_is_predicted"]
    posting = normalise_posting(row, "us", 12)
    assert posting is not None
    assert not posting.salary_is_predicted
    assert posting.salary_flags == ["unknown_prediction_status"]


@pytest.mark.asyncio
async def test_tool_returns_compact_content_artifact_and_validation_errors():
    async with httpx.AsyncClient() as client:
        tool = make_search_jobs(ProviderRouter(AdzunaClient(config(), client)))
        args = {"what": "Data Analyst", "where": "Bangalore", "country": "in"}
        response = await tool.ainvoke(
            {"type": "tool_call", "id": "call-1", "name": tool.name, "args": args}
        )
        errors = await tool.ainvoke({**args, "page": 0})
        predicted = await tool.ainvoke({**args, "what": "predicted salaries"})
    assert isinstance(response, ToolMessage)
    assert len(response.artifact) == 50
    assert isinstance(response.artifact[0], JobPosting)
    summary = json.loads(response.content)
    assert summary["returned"] == summary["disclosed_salary_count"] == 50
    assert len(summary["sample_titles"]) == 5
    assert "description" not in summary
    assert "Invalid search arguments" in errors
    assert json.loads(predicted)["disclosed_salary_count"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("status, body", [(429, ""), (401, ""), (200, ""), (200, "bad json")])
async def test_http_cap_counts_failures_and_prevents_retry_or_pagination(status, body, monkeypatch):
    from app.errors import ProviderBudgetExhausted

    async def no_delay(_):
        return None

    monkeypatch.setattr(asyncio, "sleep", no_delay)
    with respx.mock(assert_all_called=False) as mock:
        first = mock.get(URL).respond(status, text=body)
        next_page = mock.get(f"{BASE_URL}/in/search/2").respond(200, json=payload())
        async with httpx.AsyncClient() as client:
            provider = AdzunaClient(
                config().model_copy(update={"adzuna_http_budget": 1}),
                client,
                live=True,
            )
            with pytest.raises(ProviderError if status != 429 else ProviderBudgetExhausted):
                await provider.search(QUERY)
            with pytest.raises(ProviderBudgetExhausted):
                await provider.search(QUERY.model_copy(update={"page": 2}))
            assert first.call_count == provider.http_attempts["standalone"] == 1
            assert next_page.call_count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "country, currency, ceiling",
    [
        ("in", "INR", 2_000_000),
        ("us", "USD", 200_000),
        ("de", "EUR", 180_000),
    ],
)
async def test_market_fixture_salary_values_match_currency_scale(country, currency, ceiling):
    provider = AdzunaClient(config(), None, market_fixtures=True)
    page = await provider.search(QUERY.model_copy(update={"country": country}))
    priced = [posting for posting in page.postings if posting.salary_max is not None]
    assert priced and all(
        row.salary_currency == currency
        and row.salary_max < ceiling
        and row.source == "adzuna:fixture"
        for row in priced
    )


@pytest.mark.asyncio
async def test_search_terms_cannot_change_provider_destination():
    term = "https://example.invalid/?target=other"

    def respond(request):
        assert request.url.host == "api.adzuna.com"
        assert request.url.params["what"] == term
        return httpx.Response(200, json=payload())

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        provider = AdzunaClient(config(), client, live=True)
        assert (await provider.search(QUERY.model_copy(update={"what": term}))).postings
