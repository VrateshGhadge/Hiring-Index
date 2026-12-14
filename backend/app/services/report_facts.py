import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from app.config import Settings
from app.models.brief import HiringOutlook, Recommendation, SalaryBand, StatsBundle
from app.models.domain import JobPosting, ParsedRequest, PostingFeatures
from app.services.salary import FACTORS

Confidence = Literal["High", "Medium", "Low"]
LEVELS = ("Low", "Medium", "High")
PERIOD_LABELS = {
    "annual": "year",
    "monthly": "month",
    "weekly": "week",
    "daily": "day",
    "hourly": "hour",
}


@dataclass(frozen=True)
class Fact:
    stat_id: str
    n: int
    sentences: tuple[str, ...]
    mixed: bool = False


def confidence(n: int, *, mixed: bool = False, downgrade: bool = False) -> Confidence:
    index = 2 if n >= 50 else 1 if n >= 20 else 0
    return LEVELS[max(0, index - int(mixed) - int(downgrade))]


def pay_text(value: float, currency: str, period: str) -> str:
    return f"{currency} {value:,.2f}".rstrip("0").rstrip(".") + f" per {PERIOD_LABELS[period]}"


def equivalent_pay_text(value: float, currency: str, period: str) -> tuple[str, ...]:
    per = f"per {PERIOD_LABELS[period]}"
    glyph = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£"}.get(currency)
    figures = []
    if glyph:
        text = f"{value:,.2f}".rstrip("0").rstrip(".")
        figures.append(f"{glyph}{text} {per}")
    scales = [(1_000, "k")]
    if currency == "INR":
        scales.extend(((100_000, " lakh"), (100_000, "L")))
    for divisor, suffix in scales:
        if value >= divisor:
            scaled = f"{value / divisor:.3f}".rstrip("0").rstrip(".")
            shown = float(scaled)
            if math.isclose(shown * divisor, value, rel_tol=0, abs_tol=0.005):
                figures.append(f"{glyph or currency + ' '}{scaled}{suffix} {per}")
    return tuple(figures)


def entity_text(value: str) -> str | None:
    if re.fullmatch(r"[\w .+#&'()/–-]{1,100}", value):
        return f"“{value}”"
    return None


def build_facts(stats: StatsBundle) -> dict[str, Fact]:
    n = stats.demand.postings_n
    demand = stats.demand
    facts = [
        Fact(
            "demand.postings_n",
            n,
            (
                f"The sample contains {n:,} relevant postings.",
                f"The analysis covers {n:,} relevant postings.",
            ),
        ),
        Fact(
            "demand.last_7_days_n",
            demand.last_7_days_n,
            (
                f"{demand.last_7_days_n:,} "
                f"{'posting was' if demand.last_7_days_n == 1 else 'postings were'} "
                "published in the last 7 days.",
                f"The last 7 days account for {demand.last_7_days_n:,} postings.",
            ),
        ),
        Fact(
            "demand.last_30_days_n",
            demand.last_30_days_n,
            (
                f"{demand.last_30_days_n:,} "
                f"{'posting was' if demand.last_30_days_n == 1 else 'postings were'} "
                "published in the last 30 days.",
                f"The last 30 days account for {demand.last_30_days_n:,} postings.",
            ),
        ),
        Fact(
            "demand.undated_n",
            demand.undated_n,
            (
                f"{demand.undated_n:,} postings lack a usable publication date.",
                f"A usable publication date was unavailable for {demand.undated_n:,} postings.",
            ),
        ),
    ]
    comp = stats.compensation
    for key, label in (
        ("median", "median"),
        ("p25", "25th percentile"),
        ("p75", "75th percentile"),
    ):
        value = getattr(comp, key)
        if comp.usable_n and value is not None:
            amount = pay_text(value, comp.currency, comp.period)
            facts.append(
                Fact(
                    f"compensation.{key}",
                    comp.usable_n,
                    (
                        f"The {label} of usable pay is {amount}.",
                        f"Among usable salary observations, the {label} is {amount}.",
                        *(
                            f"The {label} of usable pay is {alternate}."
                            for alternate in equivalent_pay_text(value, comp.currency, comp.period)
                        ),
                    ),
                )
            )
    groups = (
        ("skills", stats.skills, n),
        ("employers", stats.employers, n),
        ("categories", stats.categories, stats.category_known_n),
        ("work_modes", stats.work_modes, stats.work_mode_known_n),
    )
    for section, entries, basis in groups:
        if not entries or not basis:
            continue
        leading = entries[0]
        name = entity_text(leading.work_mode if section == "work_modes" else leading.name)
        if name is None:
            continue
        percentage = f"{leading.share:.1%}"
        qualifier = {
            "skills": "relevant postings mention",
            "employers": "relevant postings list",
            "categories": "postings with a known category list",
            "work_modes": "postings with a known arrangement list",
        }[section]
        mixed = len(entries) >= 2 and abs(leading.share - entries[1].share) <= 0.1000000001
        facts.append(
            Fact(
                f"{section}.0.share",
                leading.count,
                (
                    f"{percentage} of {qualifier} {name} ({leading.count:,} of {basis:,}).",
                    f"For {name}, the measured share is {percentage} of "
                    + qualifier.rsplit(" ", 1)[0]
                    + f" ({leading.count:,} of {basis:,}).",
                ),
                mixed,
            )
        )
    return {fact.stat_id: fact for fact in facts if fact.stat_id in stats.evidence}


def outlook_signals(stats: StatsBundle) -> tuple[HiringOutlook, tuple[str, str]]:
    demand = stats.demand
    n = demand.postings_n
    if n < 20:
        sentences = (
            "Evidence is thin. This label is a directional proxy based on observed postings.",
            "The posting sample is thin. Treat this label as a directional demand proxy.",
        )
        return HiringOutlook(
            rating="Competitive",
            reason=sentences[0],
            stat_ids=["demand.postings_n"],
        ), sentences

    score = 2 if n >= 150 else int(n >= 50)
    signals = []
    keys = ["demand.postings_n"]
    signals.append(f"{n:,} relevant postings")
    if stats.top_employers_share >= 0.65:
        score += 1
        signals.append(
            f"the top employers accounting for {stats.top_employers_share:.1%} of postings"
        )
        keys.append("top_employers_share")
    dated = n - demand.undated_n
    if dated >= 20 and (dated - demand.last_30_days_n) / dated >= 0.40:
        score += 1
        signals.append(
            f"{(dated - demand.last_30_days_n) / dated:.1%} of dated postings older than 30 days"
        )
        keys.extend(("demand.undated_n", "demand.last_30_days_n"))
    comp = stats.compensation
    if (
        comp.usable_n >= 20
        and comp.median
        and comp.p75 is not None
        and comp.p25 is not None
        and (comp.p75 - comp.p25) / comp.median >= 0.40
    ):
        score += 1
        signals.append(
            f"an interquartile pay range of {(comp.p75 - comp.p25) / comp.median:.1%} of median pay"
        )
        keys.extend(("compensation.p25", "compensation.p75", "compensation.median"))

    rating = "Hard to fill" if score >= 4 else "Competitive" if score >= 2 else "Favourable"
    labels = (
        ", ".join(signals[:-1]) + " and " + signals[-1]
        if len(signals) > 1
        else (signals[0] if signals else "limited measured posting pressure")
    )
    sentences = (
        f"The directional posting-based proxy reflects {labels}.",
        f"Observed demand signals behind this directional proxy include {labels}.",
    )
    return HiringOutlook(rating=rating, reason=sentences[0], stat_ids=keys), sentences


def recommended_title(
    request: ParsedRequest,
    postings: list[JobPosting],
    features: dict[str, PostingFeatures],
) -> str:
    buckets: dict[str, Counter[str]] = defaultdict(Counter)
    for row in postings:
        item = features.get(row.id)
        if request.seniority != "any" and (not item or item.seniority != request.seniority):
            continue
        title = " ".join(row.title.split())
        key = " ".join(re.findall(r"[\w+#]+", title.casefold()))
        if key:
            buckets[key][title] += 1
    if not buckets:
        return request.role or "Requested role"
    best = min(buckets, key=lambda key: (-buckets[key].total(), key))
    return min(buckets[best], key=lambda title: (-buckets[best][title], title.casefold(), title))


def round_salary(value: float, currency: str, period: str) -> float:
    base = 100_000 if currency == "INR" else 1_000
    approximate = base / FACTORS[period]
    step = Decimal(str(base if period == "annual" else 10 ** round(math.log10(approximate))))
    if value < float(step):
        step = Decimal("0.01")
    return float((Decimal(str(value)) / step).quantize(Decimal("1"), ROUND_HALF_UP) * step)


def recommendation_rules(
    stats: StatsBundle,
    request: ParsedRequest,
    postings: list[JobPosting],
    features: dict[str, PostingFeatures],
    settings: Settings,
) -> tuple[Recommendation, tuple[str, str]]:
    comp = stats.compensation
    group = next((row for row in stats.seniority_pay if row.seniority == request.seniority), None)
    if group and group.n >= 15 and group.p40 is not None and group.p80 is not None:
        bounds = (group.p40, group.p80)
        salary_stat_ids = [f"seniority_pay.{group.seniority}.{key}" for key in ("p40", "p80")]
    elif comp.usable_n >= 15 and comp.median is not None and comp.p75 is not None:
        bounds = (comp.median, comp.p75)
        salary_stat_ids = ["compensation.median", "compensation.p75"]
    else:
        bounds = None
        salary_stat_ids = []

    band = None
    salary_reason = None
    if bounds:
        low, high = (round_salary(value, comp.currency, comp.period) for value in bounds)
        if low > 0:
            band = SalaryBand(minimum=low, maximum=high)
        else:
            salary_reason = "Observed values are below the precision of a usable pay band."
            salary_stat_ids = []
    else:
        salary_reason = (
            "No usable normalized pay observations were available."
            if not comp.usable_n
            else "The usable pay sample is too small to recommend a band."
        )

    chosen = [skill for skill in stats.skills if skill.share >= settings.nice_to_have_skill_share][
        :7
    ]
    must_have = [skill.name for skill in chosen if skill.share >= settings.must_have_skill_share]
    optional = [skill.name for skill in chosen if skill.share < settings.must_have_skill_share]
    if band:
        wording = (
            "The pay band follows the usable normalized salary evidence.",
            "Use the pay band as a starting point based on the usable salary observations.",
        )
    else:
        wording = (
            "The usable pay evidence does not support a salary band.",
            "Leave the salary band open until more usable pay evidence is available.",
        )
    return Recommendation(
        job_title=recommended_title(request, postings, features),
        salary_min=band.minimum if band else None,
        salary_max=band.maximum if band else None,
        salary_band=band,
        salary_stat_ids=salary_stat_ids,
        salary_reason=salary_reason,
        currency=comp.currency,
        period=comp.period,
        top_skills=[skill.name for skill in chosen],
        must_have_skills=must_have,
        nice_to_have_skills=optional,
        rationale=wording[0],
    ), wording
