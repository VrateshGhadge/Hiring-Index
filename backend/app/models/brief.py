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
    disclosed_n: Count = Field(description="Relevant postings with usable employer-disclosed pay.")
    disclosure_rate: Share = Field(
        description="Fraction of relevant postings with usable disclosed pay."
    )
    histogram: list[HistogramBin] = Field(description="Counts grouped into pay bands.")
    currency: CurrencyCode = Field(description="Currency used for all figures in this section.")
    period: SalaryPeriod = Field(description="Pay period used for all figures in this section.")


class SkillStat(BaseModel):
    name: str = Field(description="Canonical skill name after merging spelling variants.")
    count: Count = Field(
        description="Relevant postings mentioning the skill, counted once per posting."
    )
    share: Share = Field(description="Fraction of relevant postings mentioning the skill.")


class EmployerStat(BaseModel):
    name: str = Field(description="Canonical employer name.")
    count: Count = Field(description="Relevant postings from the employer.")


class SeniorityPay(BaseModel):
    seniority: Seniority = Field(description="Seniority group used to segment pay.")
    median: SalaryAmount | None = Field(description="Median disclosed pay for this group.")
    n: Count = Field(description="Postings with usable pay supporting this group.")
    currency: CurrencyCode = Field(description="Currency used for the group.")
    period: SalaryPeriod = Field(description="Pay period used for the group.")


class WorkModeShare(BaseModel):
    work_mode: WorkMode = Field(description="Work arrangement being counted, or any if unknown.")
    count: Count = Field(description="Relevant postings classified in this group.")
    share: Share = Field(description="Fraction of relevant postings in this group.")


class StatsBundle(BaseModel):
    demand: DemandStats = Field(description="Posting volume and recency.")
    compensation: CompStats = Field(description="Disclosed pay statistics.")
    skills: list[SkillStat] = Field(description="Skill mentions across relevant postings.")
    employers: list[EmployerStat] = Field(description="Employer posting counts.")
    seniority_pay: list[SeniorityPay] = Field(description="Disclosed pay split by seniority.")
    work_modes: list[WorkModeShare] = Field(description="Distribution by work arrangement.")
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
