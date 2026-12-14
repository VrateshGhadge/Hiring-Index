from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

CountryCode = Annotated[str, Field(pattern=r"^[A-Z]{2}$")]
CurrencyCode = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Seniority = Literal["entry", "mid", "senior", "lead", "any"]
WorkMode = Literal["onsite", "hybrid", "remote", "any"]
SalaryPeriod = Literal["annual", "monthly", "weekly", "daily", "hourly"]
DetectedPeriod = Literal["annual", "monthly", "weekly", "daily", "hourly", "unknown"]
SalaryAmount = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class Ambiguity(BaseModel):
    field: str = Field(description="Request field that needs clarification.")
    reason: str = Field(description="Why the current value is missing or unclear.")
    severity: Literal["blocking", "high", "optional"] = Field(
        description="Whether the ambiguity warrants a pause or can use a stated assumption."
    )


class ParsedRequest(BaseModel):
    role: str | None = Field(default=None, description="Job title in the hiring request.")
    title_variants: list[str] = Field(
        default_factory=list, description="Explicit alternate job titles supplied by the user."
    )
    role_family: str | None = Field(
        default=None, description="Role group such as software or civil."
    )
    location_text: str | None = Field(default=None, description="Location in the user's own words.")
    city: str | None = Field(default=None, description="Parsed city name.")
    region: str | None = Field(default=None, description="Parsed state, province or region.")
    country_code: CountryCode | None = Field(default=None, description="ISO 3166-1 alpha-2 code.")
    seniority: Seniority = Field(default="any", description="Requested career level.")
    work_mode: WorkMode = Field(default="any", description="Requested work arrangement.")
    currency: CurrencyCode | None = Field(default=None, description="Preferred ISO 4217 currency.")
    salary_period_pref: SalaryPeriod = Field(default="annual", description="Preferred pay period.")
    extra_notes: str = Field(
        default="", description="Additional constraints captured from the user."
    )
    ambiguities: list[Ambiguity] = Field(
        default_factory=list, description="Remaining issues in the parsed request."
    )

    @field_validator("currency", mode="before")
    @classmethod
    def normalise_currency_preference(cls, value: object) -> object:
        if isinstance(value, str):
            code = value.strip().upper()
            if code in {"ANY", "UNK"} or len(code) != 3 or not code.isascii() or not code.isalpha():
                return None
            return code
        return value


class ClarifyOption(BaseModel):
    value: str = Field(description="Stable value submitted when this option is selected.")
    label: str = Field(description="Human-readable option text.")


class ClarifyQuestion(BaseModel):
    id: str = Field(description="Stable question ID used to match an answer.")
    field: str = Field(description="The request field that this question clarifies.")
    title: str = Field(description="The question shown to the user.")
    options: list[ClarifyOption] = Field(
        default_factory=list, description="Suggested answers for the user to choose from."
    )
    allow_free_text: bool = Field(default=True, description="Whether custom answers are allowed.")


class ClarifyAnswers(BaseModel):
    answers: dict[str, str | None] = Field(
        default_factory=dict,
        description="Answers by question ID, with null for an unanswered item.",
    )
    free_text: str | None = Field(
        default=None, description="Additional answer in the user's words."
    )
    skipped: bool = Field(
        default=False, description="Whether the user chose to proceed with defaults."
    )


class SearchQuery(BaseModel):
    what: str = Field(description="Title or keywords for a single jobs API search.")
    where: str | None = Field(
        default=None, description="Location override for this query, if different from the plan."
    )

    country: str | None = Field(default=None, description="Provider country code for this search.")
    max_days_old: int = Field(default=30, ge=1, description="Maximum age of postings in days.")
    page: int = Field(default=1, ge=1, description="One-based page number.")
    results_per_page: int = Field(default=50, ge=1, le=50, description="Maximum rows per page.")


class SearchPlan(BaseModel):
    title_variants: list[str] = Field(min_length=1, description="Job titles covered by the search.")
    location: str = Field(description="Geographic area to search by default.")
    country_code: CountryCode = Field(description="ISO 3166-1 alpha-2 code for the jobs API.")
    max_days_old: int = Field(ge=1, description="Maximum age of a posting in days.")
    target_postings: int = Field(ge=1, description="Desired number of postings to analyse.")
    queries: list[SearchQuery] = Field(
        min_length=1, description="Jobs API queries in search order."
    )
    broaden_level: int = Field(
        default=0, ge=0, le=2, description="Number of broadened searches so far."
    )
    rationale: str = Field(description="Why these search criteria suit the request.")


class JobPosting(BaseModel):
    id: str = Field(description="Stable posting identifier used to link evidence.")
    source: str = Field(description="Provider that returned the original posting.")
    title: str = Field(description="Job title from the listing.")
    company: str | None = Field(default=None, description="Hiring company, if reported.")
    location_text: str | None = Field(
        default=None, description="Location display text from the listing."
    )
    area: list[str] = Field(
        default_factory=list, description="Location hierarchy from broad to local."
    )
    country_code: CountryCode | None = Field(default=None, description="ISO 3166-1 alpha-2 code.")
    created_at: datetime | None = Field(default=None, description="Time the posting was published.")
    url: str | None = Field(default=None, description="Link to the original posting.")
    description: str = Field(
        default="", description="Plain posting text, truncated by the provider adapter."
    )
    salary_min: float | None = Field(
        default=None, allow_inf_nan=False, description="Raw lower pay bound before validation."
    )
    salary_max: float | None = Field(
        default=None, allow_inf_nan=False, description="Raw upper pay bound before validation."
    )
    salary_is_predicted: bool = Field(
        default=False, description="Whether the provider estimated the pay."
    )
    salary_flags: list[str] = Field(
        default_factory=list, description="Provider salary problems detected before normalisation."
    )
    salary_currency: CurrencyCode | None = Field(
        default=None, description="Original ISO 4217 code."
    )
    contract_type: str | None = Field(default=None, description="Contract category, if declared.")
    contract_time: str | None = Field(default=None, description="Schedule category, if declared.")
    category: str | None = Field(default=None, description="Provider category for the job.")


class NormalisedSalary(BaseModel):
    annual_min: SalaryAmount | None = Field(description="Annual lower bound when available.")
    annual_max: SalaryAmount | None = Field(description="Annual upper bound when available.")
    annual_mid: SalaryAmount | None = Field(
        description="Annual point value used for statistics, if usable."
    )
    currency: CurrencyCode = Field(description="ISO 4217 currency of the annual values.")
    period_detected: DetectedPeriod = Field(description="Detected pay period before annualising.")
    converted_from_currency: CurrencyCode | None = Field(
        default=None, description="Source currency when an exchange-rate conversion was applied."
    )
    flags: list[str] = Field(
        default_factory=list, description="Pay adjustments, exclusions or caveats."
    )


class PostingFeatures(BaseModel):
    posting_id: str = Field(description="Posting identifier supplied with the input text.")
    is_relevant: bool = Field(
        description="Whether the posting matches the configured search scope."
    )
    relevance_reason: str = Field(
        description="Reason for the relevance decision in at most 12 words."
    )
    seniority: Seniority = Field(
        description="Seniority supported by the posting, or any if unknown."
    )
    work_mode: WorkMode = Field(
        description="Work arrangement supported by the posting, or any if unknown."
    )
    skills: list[str] = Field(description="Requested skills as written in the posting.")

    @field_validator("relevance_reason")
    @classmethod
    def limit_reason_words(cls, value: str) -> str:
        if len(value.split()) > 12:
            raise ValueError("Relevance reason must be at most 12 words.")
        return value
