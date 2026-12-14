from datetime import date, datetime

import httpx
import pytest
import respx

from app.models.domain import JobPosting
from app.services.dedupe import dedupe_postings
from app.services.fx import ECB_DATE, ExchangeRate, FxClient
from app.services.salary import assess_salary, normalise_salary, salary_flag_counts


def job(**changes) -> JobPosting:
    return JobPosting(
        **{
            "source": "adzuna",
            "id": "1",
            "title": "Senior Data Analyst",
            "company": "Sample Company Pvt Ltd",
            "location_text": "Austin, Texas",
            "salary_currency": "USD",
            "salary_min": 80_000,
            "salary_max": 100_000,
            **changes,
        }
    )


@pytest.mark.parametrize(
    ("low", "high", "description", "currency", "period", "result"),
    [
        (25, 30, "$25–$30 per hour", "USD", "hourly", 57_200),
        (200, 200, "$200 / day", "USD", "daily", 52_000),
        (1000, 2000, "$2000 per week", "USD", "weekly", 78_000),
        (6000, 8000, "$8000 per month", "USD", "monthly", 84_000),
        (80_000, 100_000, "", "USD", "annual", 90_000),
        (600_000, 800_000, "", "INR", "annual", 700_000),
        (75_000, 75_000, "75000/month", "INR", "monthly", 900_000),
    ],
)
def test_annualises_supported_periods(low, high, description, currency, period, result):
    salary = normalise_salary(
        job(salary_min=low, salary_max=high, description=description, salary_currency=currency)
    )
    assert salary is not None
    assert salary.annual_mid == result
    assert salary.period_detected == period
    assert (f"{period}_annualised" in salary.flags) == (period != "annual")


@pytest.mark.parametrize(
    ("changes", "flag"),
    [
        ({"salary_is_predicted": True}, "predicted_excluded"),
        ({"salary_min": 0}, "invalid_salary_bound"),
        ({"salary_min": -5}, "invalid_salary_bound"),
        ({"salary_min": 101_000}, "inverted_salary_range"),
        ({"salary_max": 10_000_000}, "salary_outlier"),
        ({"salary_min": None, "salary_max": None}, "missing_salary"),
        ({"salary_min": 300, "salary_max": 300}, "uncertain_salary_period"),
    ],
)
def test_unusable_salary_is_excluded_with_reason(changes, flag):
    assessment = assess_salary(job(**changes))
    assert assessment.salary is None
    assert salary_flag_counts([assessment]) == {flag: 1}


def test_one_sided_and_fx():
    rate = ExchangeRate("USD", "INR", 90, date(2026, 12, 11), "Frankfurter")
    converted = normalise_salary(job(salary_max=None), rate)
    assert converted is not None
    assert converted.annual_max is None
    assert converted.annual_min == converted.annual_mid == 7_200_000
    assert converted.flags == ["one_sided", "currency_converted"]
    assert "90 INR (Frankfurter, 2026-12-11)" in rate.run_note()


@pytest.mark.asyncio
async def test_fx_cache_and_dated_fallback():
    with respx.mock:
        route = respx.get("https://api.frankfurter.dev/v2/rate/USD/INR").respond(
            200, json={"base": "USD", "quote": "INR", "rate": 90, "date": "2026-12-11"}
        )
        async with httpx.AsyncClient() as client:
            fx = FxClient(client, live=True)
            rate = await fx.rate("USD", "INR")
            assert rate is not None and rate.rate == 90
            assert rate == await fx.rate("USD", "INR")
            assert route.call_count == 1
            offline = await FxClient(client).rate("USD", "INR")
            assert offline is not None and offline.date == ECB_DATE
            assert offline.source == "ECB fallback"


@pytest.mark.asyncio
async def test_fx_network_failure_falls_back():
    with respx.mock:
        respx.get("https://api.frankfurter.dev/v2/rate/USD/INR").respond(500)
        async with httpx.AsyncClient() as client:
            rate = await FxClient(client, live=True).rate("USD", "INR")
    assert rate and rate.source == "ECB fallback"


def test_dedupe_exact_id_and_canonical_url():
    one = job(url="https://www.example.com/job?job=42&utm_source=a")
    other = job(id="2", url="http://example.com/job?job=42#details")
    distinct = job(id="3", url="https://example.com/job?job=43", company="Another Inc")
    kept, removed, reasons = dedupe_postings([one, one, other, distinct])
    assert {posting.id for posting in kept} == {"1", "3"}
    assert removed == 2
    assert reasons["provider_id"] == reasons["canonical_url"] == 1


def test_dedupe_prefers_pay_then_description_then_recency():
    old = job(description="Short text", salary_min=None, salary_max=None)
    new = job(id="2", title="Data Analyst", company="Sample Company", description="Longer text")
    best = job(
        id="3",
        title="Data Analyst",
        company="Sample Company",
        description="Longer text",
        created_at=datetime(2026, 12, 1),
    )
    other_company = job(id="4", company="Other")
    other_city = job(id="5", location_text="Dallas, Texas")
    kept, removed, reasons = dedupe_postings([old, new, best, other_company, other_city])
    assert {posting.id for posting in kept} == {"3", "4", "5"}
    assert removed == reasons["normalised_key"] == 2


def test_fuzzy_dedupe_is_provider_agnostic():
    primary = job(title="Data Platform Engineer")
    partner = job(
        id="2",
        source="fixture-partner",
        title="Engineer Data Platform",
        company="Sample Company Inc",
    )
    kept, removed, reasons = dedupe_postings([primary, partner])
    assert kept == [primary]
    assert removed == reasons["fuzzy_title"] == 1
