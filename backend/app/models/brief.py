from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from .domain import (
    ClarifyAnswers,
    ClarifyQuestion,
    CurrencyCode,
    ParsedRequest,
    SalaryAmount,
    SalaryPeriod,
    Seniority,
    WorkMode,
)

Count = Annotated[int, Field(ge=0)]
Share = Annotated[float, Field(ge=0, le=1)]


class DemandStats(BaseModel):
    postings_n: Count = Field(description="Number of relevant, deduplicated postings analysed.")
    last_7_days_n: Count = Field(description="Relevant postings published in the last seven days.")
    last_30_days_n: Count = Field(description="Relevant postings published in the last 30 days.")
    undated_n: Count = Field(description="Relevant postings with no usable publication date.")
    median_age_days: float | None = Field(
        default=None,
        description="Median elapsed whole days for postings with a usable publication date.",
    )
    last_7_days_share: Share = Field(
        default=0,
        description="Fraction of all relevant postings published less than seven days ago.",
    )
    last_30_days_share: Share = Field(
        default=0, description="Fraction of all relevant postings published less than 30 days ago."
    )


class HistogramBin(BaseModel):
    lower: SalaryAmount = Field(description="Lower boundary of the pay band.")
    upper: SalaryAmount = Field(description="Upper boundary of the pay band.")
    count: Count = Field(description="Postings assigned to the band.")


class CompStats(BaseModel):
    median: SalaryAmount | None = Field(
        description="Median among postings with usable disclosed pay."
    )
    p25: SalaryAmount | None = Field(description="25th percentile of disclosed pay.")
    p75: SalaryAmount | None = Field(description="75th percentile of disclosed pay.")
    disclosed_n: Count = Field(
        description="Relevant postings with employer-disclosed pay, including unusable amounts."
    )
    disclosure_rate: Share = Field(
        description="Fraction of relevant postings with employer-disclosed pay."
    )
    histogram: list[HistogramBin] | None = Field(description="Counts grouped into pay bands.")
    currency: CurrencyCode = Field(description="Currency used for all figures in this section.")
    period: SalaryPeriod = Field(description="Pay period used for all figures in this section.")
    usable_n: Count = Field(
        default=0, description="Disclosed salaries with a valid comparable midpoint."
    )
    missing_n: Count = Field(
        default=0, description="Postings with neither disclosed nor predicted pay."
    )
    unverified_n: Count = Field(default=0, description="Pay observations with unknown origin.")
    predicted_n: Count = Field(
        default=0, description="Postings whose pay was estimated by the provider."
    )
    minimum: SalaryAmount | None = Field(
        default=None, description="Smallest normalized salary midpoint."
    )
    maximum: SalaryAmount | None = Field(
        default=None, description="Largest normalized salary midpoint."
    )
    bin_start: SalaryAmount | None = Field(
        default=None, description="Lower edge of the first pay band."
    )
    bin_width: SalaryAmount | None = Field(
        default=None, description="Shared width of the histogram pay bands."
    )
    excluded: dict[str, Count] = Field(
        default_factory=dict, description="Count of salary observations excluded under each reason."
    )
    limitations: dict[str, str] = Field(
        default_factory=dict,
        description="Reasons that specific compensation statistics are unavailable.",
    )
    fx_notes: list[str] = Field(
        default_factory=list,
        description="Dated exchange-rate sources used to make salaries comparable.",
    )


class SkillStat(BaseModel):
    name: str = Field(description="Canonical skill name after merging spelling variants.")
    count: Count = Field(
        description="Relevant postings mentioning the skill, counted once per posting."
    )
    share: Share = Field(description="Fraction of relevant postings mentioning the skill.")


class EmployerStat(BaseModel):
    name: str = Field(description="Canonical employer name.")
    count: Count = Field(description="Relevant postings from the employer.")
    share: Share = Field(
        default=0, description="Fraction of all relevant postings from this employer."
    )
    is_staffing_agency: bool = Field(
        default=False,
        description="Whether the company name identifies staffing or recruiting activity.",
    )


class SeniorityPay(BaseModel):
    seniority: Seniority = Field(description="Seniority group used to segment pay.")
    median: SalaryAmount | None = Field(description="Median disclosed pay for this group.")
    n: Count = Field(description="Postings with usable pay supporting this group.")
    currency: CurrencyCode = Field(description="Currency used for the group.")
    period: SalaryPeriod = Field(description="Pay period used for the group.")


class WorkModeShare(BaseModel):
    work_mode: WorkMode = Field(description="Work arrangement being counted, or any if unknown.")
    count: Count = Field(description="Relevant postings classified in this group.")
    share: Share = Field(description="Fraction of postings with a known work mode in this group.")


class CategoryShare(BaseModel):
    name: str = Field(description="Provider category label.")
    count: Count = Field(description="Relevant postings in this category.")
    share: Share = Field(description="Fraction of postings with a known category in this group.")


class StatsBundle(BaseModel):
    demand: DemandStats = Field(description="Posting volume and recency.")
    compensation: CompStats = Field(description="Disclosed pay statistics.")
    skills: list[SkillStat] = Field(description="Skill mentions across relevant postings.")
    employers: list[EmployerStat] = Field(description="Employer posting counts.")
    seniority_pay: list[SeniorityPay] = Field(description="Disclosed pay split by seniority.")
    work_modes: list[WorkModeShare] = Field(description="Distribution by work arrangement.")
    top_employers_share: Share = Field(
        default=0,
        description="Fraction of relevant postings from the eight highest-volume employers.",
    )
    categories: list[CategoryShare] = Field(
        default_factory=list,
        description="Provider categories among postings with a known category.",
    )
    category_known_n: Count = Field(
        default=0, description="Relevant postings that reported a provider category."
    )
    work_mode_known_n: Count = Field(
        default=0, description="Relevant postings that reported a usable work arrangement."
    )
    synthetic: bool = Field(
        default=False, description="Whether the statistics include synthetic fixture data."
    )
    evidence: dict[str, list[str]] = Field(
        description="Posting IDs supporting each named statistic."
    )


class Insight(BaseModel):
    text: str = Field(description="A concise finding supported by the cited statistic.")
    confidence: Literal["High", "Medium", "Low"] = Field(
        description="Confidence assigned by code using the documented evidence thresholds."
    )
    n: Count = Field(description="Number of postings supporting the finding.")
    stat_id: str = Field(description="Key for the supporting statistic in the evidence map.")
    evidence_ids: list[str] = Field(description="Posting IDs that support the finding.")


class Recommendation(BaseModel):
    job_title: str = Field(description="Suggested job title to use when advertising the role.")
    salary_min: SalaryAmount | None = Field(
        description="Lower recommended pay bound, if justified."
    )
    salary_max: SalaryAmount | None = Field(
        description="Upper recommended pay bound, if justified."
    )
    currency: CurrencyCode = Field(description="Currency of the suggested pay band.")
    period: SalaryPeriod = Field(description="Pay period of the suggested pay band.")
    top_skills: list[str] = Field(description="Skills to lead with in the job description.")


class HiringOutlook(BaseModel):
    rating: Literal["Favourable", "Competitive", "Hard to fill"] = Field(
        description="Overall hiring outlook derived from the observed evidence."
    )
    reason: str = Field(description="One-line reason for the rating, grounded in the results.")


class RunNotes(BaseModel):
    questions: list[ClarifyQuestion] = Field(
        description="Clarifying questions shown during this run."
    )
    answers: ClarifyAnswers | None = Field(
        description="Clarification response, if one was submitted."
    )
    postings_analysed: Count = Field(
        description="Relevant, deduplicated postings included in analysis."
    )
    assumptions: list[str] = Field(
        description="Assumptions made to complete the search or analysis."
    )
    limitations: list[str] = Field(description="Caveats and shortfalls that affect interpretation.")
    broaden_level: int = Field(ge=0, le=2, description="Number of broadened searches performed.")


class Brief(BaseModel):
    brief_id: str = Field(description="Stable ID of the completed market brief.")
    generated_at: datetime = Field(description="Time the brief was generated.")
    request: ParsedRequest = Field(description="Final scope of the hiring request.")
    summary: str = Field(description="Two or three sentences about this role and location.")
    stats: StatsBundle = Field(description="Computed statistics and their underlying posting IDs.")
    insights: list[Insight] = Field(description="Evidence-backed findings and confidence levels.")
    recommendation: Recommendation = Field(
        description="Suggested title, salary band and top skills."
    )
    outlook: HiringOutlook = Field(description="Overall outlook and the reason behind it.")
    run_notes: RunNotes = Field(description="What the agent asked, analysed and assumed.")
