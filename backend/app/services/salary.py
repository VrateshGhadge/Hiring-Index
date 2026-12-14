import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from app.models.domain import DetectedPeriod, JobPosting, NormalisedSalary, SalaryPeriod

from .fx import ECB_RATES, ExchangeRate

# Work-year assumptions: 40 hours or 5 days per week, 52 weeks or 12 months per year.
FACTORS: dict[SalaryPeriod, int] = {
    "hourly": 2080,
    "daily": 260,
    "weekly": 52,
    "monthly": 12,
    "annual": 1,
}
PERIODS: dict[str, SalaryPeriod] = {
    "h": "hourly",
    "hr": "hourly",
    "hour": "hourly",
    "day": "daily",
    "week": "weekly",
    "month": "monthly",
    "mo": "monthly",
    "year": "annual",
    "yr": "annual",
    "annum": "annual",
}
AMOUNT_WITH_PERIOD = re.compile(
    r"(?<![\d.])(?P<amount>\d[\d,]*(?:\.\d+)?)(?P<thousand>k)?\s*"
    r"(?:per\s+|/\s*)(?P<period>hours?|hr|h|days?|weeks?|months?|mo|years?|yr|annum)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SalaryAssessment:
    salary: NormalisedSalary | None
    flags: tuple[str, ...]


def _annual_bounds(currency: str, contract_time: str | None) -> tuple[float, float]:
    if currency == "INR":
        minimum, maximum = 120_000, 30_000_000
    else:
        ratio = ECB_RATES.get(currency, ECB_RATES["USD"]) / ECB_RATES["USD"]
        minimum, maximum = 12_000 * ratio, 1_000_000 * ratio
    schedule = (contract_time or "").casefold().replace("_", "").replace("-", "").replace(" ", "")
    return (minimum / 2 if schedule == "parttime" else minimum), maximum


def _period(
    posting: JobPosting, bounds: list[float], minimum: float, maximum: float
) -> DetectedPeriod:
    explicit = set()
    for match in AMOUNT_WITH_PERIOD.finditer(posting.description):
        amount = float(match["amount"].replace(",", "")) * (1000 if match["thousand"] else 1)
        if any(math.isclose(amount, bound, rel_tol=0.01) for bound in bounds):
            explicit.add(PERIODS[match["period"].lower().removesuffix("s")])
    if explicit:
        return explicit.pop() if len(explicit) == 1 else "unknown"
    # Search results sampled from Adzuna report annual-scale amounts without period metadata.
    if all(minimum <= bound <= maximum for bound in bounds):
        return "annual"
    candidates = [
        period
        for period, factor in FACTORS.items()
        if all(minimum <= bound * factor <= maximum for bound in bounds)
    ]
    return candidates[0] if len(candidates) == 1 else "unknown"


def assess_salary(posting: JobPosting, rate: ExchangeRate | None = None) -> SalaryAssessment:
    if posting.salary_is_predicted:
        return SalaryAssessment(None, ("predicted_excluded",))
    if posting.salary_flags:
        return SalaryAssessment(None, tuple(posting.salary_flags))
    low, high = posting.salary_min, posting.salary_max
    bounds = [value for value in (low, high) if value is not None]
    if not bounds:
        return SalaryAssessment(None, ("missing_salary",))
    if any(value <= 0 or not math.isfinite(value) for value in bounds):
        return SalaryAssessment(None, ("invalid_salary_bound",))
    if low is not None and high is not None and low > high:
        return SalaryAssessment(None, ("inverted_salary_range",))
    currency = posting.salary_currency
    if not currency:
        return SalaryAssessment(None, ("unknown_salary_currency",))

    minimum, maximum = _annual_bounds(currency, posting.contract_time)

    period = _period(posting, bounds, minimum, maximum)
    if period == "unknown":
        reason = (
            "salary_outlier"
            if any(value > maximum for value in bounds)
            else "uncertain_salary_period"
        )
        return SalaryAssessment(None, (reason,))
    factor = FACTORS[period]
    if any(bound * factor < minimum or not math.isfinite(bound * factor) for bound in bounds):
        return SalaryAssessment(None, ("salary_outlier",))
    flags = ["one_sided"] if len(bounds) == 1 else []
    if any(bound * factor > maximum for bound in bounds):
        flags.append("high_salary_with_explicit_period")
    if period != "annual":
        flags.append(f"{period}_annualised")
    converted_from = None
    if rate is not None:
        if rate.base != currency or not math.isfinite(rate.rate) or rate.rate <= 0:
            return SalaryAssessment(None, ("invalid_fx_rate",))
        if rate.quote != currency:
            converted_from, currency = currency, rate.quote
            factor *= rate.rate
            if not all(math.isfinite(bound * factor) for bound in bounds):
                return SalaryAssessment(None, ("invalid_fx_rate",))
            flags.append("currency_converted")
            if rate.source == "ECB fallback":
                flags.append("fx_fallback")

    salary = NormalisedSalary(
        annual_min=None if low is None else low * factor,
        annual_max=None if high is None else high * factor,
        annual_mid=sum(bounds) / len(bounds) * factor,
        currency=currency,
        period_detected=period,
        converted_from_currency=converted_from,
        flags=flags,
    )
    return SalaryAssessment(salary, tuple(flags))


def normalise_salary(
    posting: JobPosting, rate: ExchangeRate | None = None
) -> NormalisedSalary | None:
    return assess_salary(posting, rate).salary


def salary_flag_counts(assessments: Iterable[SalaryAssessment]) -> dict[str, int]:
    return dict(Counter(flag for assessment in assessments for flag in assessment.flags))
