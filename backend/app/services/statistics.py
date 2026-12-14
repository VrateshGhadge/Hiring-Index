import math
import re
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime

from app.models.brief import (
    CategoryShare,
    CompStats,
    DemandStats,
    EmployerStat,
    HistogramBin,
    SeniorityPay,
    SkillStat,
    StatsBundle,
    WorkModeShare,
)
from app.models.domain import JobPosting, ParsedRequest, PostingFeatures

from .dedupe import employer_key
from .fx import ExchangeRate, dated_rate
from .salary import FACTORS, assess_salary
from .skills import group_skills

RateLookup = Callable[[str, str], ExchangeRate | None]


def percentile(sorted_values: list[float], fraction: float) -> float:
    position = (len(sorted_values) - 1) * fraction
    lower = math.floor(position)
    return sorted_values[lower] + (sorted_values[math.ceil(position)] - sorted_values[lower]) * (
        position - lower
    )


def histogram(values: dict[str, float]) -> tuple[float, float, list[list[str]]]:
    low, high = min(values.values()), max(values.values())
    rough_width = (high - low) / 12 if high != low else max(low / 20, 1)
    magnitude = 10 ** math.floor(math.log10(rough_width))
    for multiplier in (1, 2, 2.5, 5, 10, 20):
        width = magnitude * multiplier
        start = math.floor(low / width) * width
        count = max(10, math.floor((high - start) / width) + 1)
        if count <= 16:
            break
    groups: list[list[str]] = [[] for _ in range(count)]
    for posting_id, value in values.items():
        index = min(math.floor((value - start) / width), count - 1)
        groups[index].append(posting_id)
    return start, width, groups


def share(n: int, denominator: int) -> float:
    return n / denominator if denominator else 0.0


def demand_stats(
    postings: list[JobPosting], as_of: datetime, evidence: dict[str, list[str]]
) -> DemandStats:
    ages = {}
    undated = []
    for posting in postings:
        created = posting.created_at
        if created is not None:
            created = created if created.tzinfo else created.replace(tzinfo=UTC)
        if created is None or created > as_of:
            undated.append(posting.id)
        else:
            ages[posting.id] = (as_of - created).days
    week = sorted(id_ for id_, age in ages.items() if age < 7)
    month = sorted(id_ for id_, age in ages.items() if age < 30)
    evidence.update(
        {
            "demand.postings_n": sorted(row.id for row in postings),
            "demand.undated_n": sorted(undated),
            "demand.median_age_days": sorted(ages),
            "demand.last_7_days_n": week,
            "demand.last_7_days_share": week,
            "demand.last_30_days_n": month,
            "demand.last_30_days_share": month,
        }
    )
    return DemandStats(
        postings_n=len(postings),
        undated_n=len(undated),
        median_age_days=percentile(sorted(ages.values()), 0.5) if ages else None,
        last_7_days_n=len(week),
        last_30_days_n=len(month),
        last_7_days_share=share(len(week), len(postings)),
        last_30_days_share=share(len(month), len(postings)),
    )


def compensation_stats(
    postings: list[JobPosting],
    features: dict[str, PostingFeatures],
    request: ParsedRequest,
    evidence: dict[str, list[str]],
    rate_lookup: RateLookup,
) -> tuple[CompStats, list[SeniorityPay]]:
    currency = request.currency or next(
        (row.salary_currency for row in postings if row.salary_currency),
        "USD",
    )
    period = request.salary_period_pref
    disclosed, predicted, missing, unverified = [], [], [], []
    values: dict[str, float] = {}
    excluded: dict[str, list[str]] = defaultdict(list)
    fx_notes: dict[str, list[str]] = defaultdict(list)
    rates: dict[str, ExchangeRate | None] = {}
    for row in postings:
        if row.salary_is_predicted:
            predicted.append(row.id)
        elif "unknown_prediction_status" in row.salary_flags:
            unverified.append(row.id)
        elif row.salary_min is not None or row.salary_max is not None or row.salary_flags:
            disclosed.append(row.id)
        else:
            missing.append(row.id)
        assessment = assess_salary(row)
        salary = assessment.salary
        if salary and salary.currency != currency:
            if salary.currency not in rates:
                rates[salary.currency] = rate_lookup(salary.currency, currency)
            rate = rates[salary.currency]
            if rate is None or rate.quote != currency:
                excluded["fx_unavailable"].append(row.id)
                continue
            assessment = assess_salary(row, rate)
            salary = assessment.salary
            if salary:
                fx_notes[rate.run_note()].append(row.id)
        if salary is None or salary.annual_mid is None:
            for reason in assessment.flags:
                excluded[reason].append(row.id)
            continue
        values[row.id] = salary.annual_mid / FACTORS[period]

    ordered = sorted(values.values())
    n = len(values)
    stats_ids = sorted(values)
    limitations: dict[str, str] = {}
    if not disclosed:
        limitations["pay"] = "No pay data was disclosed."
    elif not n:
        limitations["pay"] = "No disclosed salaries were usable."
    if n < 4:
        limitations["percentiles"] = "Quartiles require at least four usable salaries."
    if n < 5:
        limitations["histogram"] = "A histogram requires at least five usable salaries."

    start, width, bins = None, None, None
    if n >= 5:
        start, width, groups = histogram(values)
        bins = [
            HistogramBin(lower=start + i * width, upper=start + (i + 1) * width, count=len(ids))
            for i, ids in enumerate(groups)
        ]
        for i, ids in enumerate(groups):
            evidence[f"compensation.histogram.{i}.count"] = sorted(ids)
            for boundary in ("lower", "upper"):
                evidence[f"compensation.histogram.{i}.{boundary}"] = stats_ids

    evidence.update(
        {
            f"compensation.{key}": ids
            for key, ids in {
                "disclosed_n": sorted(disclosed),
                "disclosure_rate": sorted(disclosed),
                "missing_n": sorted(missing),
                "predicted_n": sorted(predicted),
                "unverified_n": sorted(unverified),
                "usable_n": stats_ids,
                "median": stats_ids,
                "p25": stats_ids if n >= 4 else [],
                "p75": stats_ids if n >= 4 else [],
                "minimum": stats_ids,
                "maximum": stats_ids,
                "bin_start": stats_ids if bins else [],
                "bin_width": stats_ids if bins else [],
                **{f"excluded.{reason}": sorted(ids) for reason, ids in excluded.items()},
            }.items()
        }
    )
    for index, note in enumerate(sorted(fx_notes)):
        evidence[f"compensation.fx_notes.{index}"] = sorted(fx_notes[note])
    grouped: dict[str, list[str]] = defaultdict(list)
    for posting_id in values:
        seniority = features[posting_id].seniority
        if seniority != "any":
            grouped[seniority].append(posting_id)
    seniority_pay = []
    for seniority, ids in sorted(grouped.items()):
        if len(ids) >= 8:
            for key in ("median", "n"):
                evidence[f"seniority_pay.{seniority}.{key}"] = sorted(ids)
            sample = sorted(values[id_] for id_ in ids)
            if len(ids) >= 15:
                for key in ("p40", "p80"):
                    evidence[f"seniority_pay.{seniority}.{key}"] = sorted(ids)
            seniority_pay.append(
                SeniorityPay(
                    seniority=seniority,
                    n=len(ids),
                    currency=currency,
                    period=period,
                    median=percentile(sample, 0.5),
                    p40=percentile(sample, 0.4) if len(ids) >= 15 else None,
                    p80=percentile(sample, 0.8) if len(ids) >= 15 else None,
                )
            )

    return CompStats(
        median=percentile(ordered, 0.5) if n else None,
        p25=percentile(ordered, 0.25) if n >= 4 else None,
        p75=percentile(ordered, 0.75) if n >= 4 else None,
        minimum=ordered[0] if n else None,
        maximum=ordered[-1] if n else None,
        disclosed_n=len(disclosed),
        usable_n=n,
        missing_n=len(missing),
        predicted_n=len(predicted),
        unverified_n=len(unverified),
        disclosure_rate=share(len(disclosed), len(postings)),
        histogram=bins,
        currency=currency,
        period=period,
        bin_start=start,
        bin_width=width,
        excluded={reason: len(ids) for reason, ids in sorted(excluded.items())},
        limitations=limitations,
        fx_notes=sorted(fx_notes),
    ), seniority_pay


def ranked(groups, limit=None):
    return sorted(groups.items(), key=lambda pair: (-len(pair[1]), pair[0]))[:limit]


def compute_statistics(
    postings: list[JobPosting],
    features: dict[str, PostingFeatures],
    request: ParsedRequest,
    as_of: datetime,
    *,
    rate_lookup: RateLookup = dated_rate,
    synthetic: bool = False,
) -> StatsBundle:
    evidence: dict[str, list[str]] = {}
    demand = demand_stats(postings, as_of, evidence)
    comp, seniority_pay = compensation_stats(postings, features, request, evidence, rate_lookup)
    employers, categories, work_modes = defaultdict(list), defaultdict(list), defaultdict(list)
    employer_display, category_display = {}, {}
    agencies = set()
    for posting in postings:
        if posting.company and (employer := employer_key(posting.company)):
            employers[employer].append(posting.id)
            # Preserve display case while removing the same legal suffixes as Part 2 dedupe.
            parts = list(re.finditer(r"[^\W_]+", posting.company))
            length = len(employer.split())
            employer_display.setdefault(employer, posting.company[: parts[length - 1].end()])
            if re.search(r"\b(staffing|recruit\w*|talent agency)\b", employer):
                agencies.add(employer)
        if posting.category and (category := posting.category.strip()):
            categories[category.casefold()].append(posting.id)
            category_display.setdefault(category.casefold(), category)
        work_mode = features[posting.id].work_mode
        if work_mode != "any":
            work_modes[work_mode].append(posting.id)
    for section, groups in (("categories", categories), ("work_modes", work_modes)):
        evidence[f"{section}.known_n"] = sorted(id_ for group in groups.values() for id_ in group)
    skill_stats, employer_stats, category_stats, work_mode_stats = [], [], [], []
    skill_groups = group_skills({row.id: features[row.id].skills for row in postings})
    top_employers = ranked(employers, 8)
    evidence["top_employers_share"] = sorted(id_ for _, ids in top_employers for id_ in ids)
    evidence["category_known_n"] = evidence["categories.known_n"]
    evidence["work_mode_known_n"] = evidence["work_modes.known_n"]
    sections = (
        ("skills", ranked(skill_groups, 10), skill_stats, len(postings)),
        ("employers", top_employers, employer_stats, len(postings)),
        ("categories", ranked(categories), category_stats, len(evidence["categories.known_n"])),
        ("work_modes", ranked(work_modes), work_mode_stats, len(evidence["work_modes.known_n"])),
    )
    for section, groups, destination, denominator in sections:
        for index, (name, ids) in enumerate(groups):
            for metric in ("count", "share"):
                evidence[f"{section}.{index}.{metric}"] = sorted(ids)
            common = {"count": len(ids), "share": share(len(ids), denominator)}
            if section == "skills":
                destination.append(SkillStat(name=name, **common))
            elif section == "employers":
                destination.append(
                    EmployerStat(
                        name=employer_display[name],
                        is_staffing_agency=name in agencies,
                        **common,
                    )
                )
            elif section == "categories":
                destination.append(CategoryShare(name=category_display[name], **common))
            else:
                destination.append(WorkModeShare(work_mode=name, **common))
    return StatsBundle(
        demand=demand,
        compensation=comp,
        seniority_pay=seniority_pay,
        skills=skill_stats,
        employers=employer_stats,
        top_employers_share=share(len(evidence["top_employers_share"]), len(postings)),
        categories=category_stats,
        work_modes=work_mode_stats,
        category_known_n=len(evidence["categories.known_n"]),
        work_mode_known_n=len(evidence["work_modes.known_n"]),
        evidence=evidence,
        synthetic=synthetic,
    )
