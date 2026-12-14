import operator
from typing import Annotated, TypedDict

from app.agent.prompts.analysis import PostingInput
from app.models.brief import Brief, StatsBundle
from app.models.domain import (
    ClarifyAnswers,
    ClarifyQuestion,
    JobPosting,
    ParsedRequest,
    PostingFeatures,
    SearchPlan,
    SearchQuery,
)
from app.models.events import RunStatus


class QAEntry(TypedDict):
    question: str
    answer: str | None


class AnalysisBatch(TypedDict):
    run_id: str
    index: int
    scope: ParsedRequest
    rows: list[PostingInput]
    quota: int


class BatchNote(TypedDict):
    index: int
    model_calls: int
    fallback: str | None
    missing_ids: list[str]
    discarded_entries: int
    uncertain_ids: list[str]


class ScoutState(TypedDict):
    # Runner writes the thread ID and request. Intake and pause read them.
    run_id: str
    request_text: str
    # Intake and apply_answers write the parsed request. Routing and planning read it.
    parsed: ParsedRequest
    # Question generation writes questions. Pause, answer merging and run notes read them.
    questions: list[ClarifyQuestion]
    # Pause writes the validated resume value. Answer merging and run notes read it.
    answers: ClarifyAnswers | None
    # Answer merging increments the round count. Routing reads it.
    clarify_rounds: int
    # Intake and answer merging record defaults. The brief reads them.
    assumptions: list[str]
    # Answer merging records each question and its answer. The brief reads them.
    qa_log: list[QAEntry]
    # Planning and broadening write the search plan. Fetching reads it.
    plan: SearchPlan | None
    # Parallel fetch nodes append postings. Deduplication reads them.
    raw_postings: Annotated[list[JobPosting], operator.add]
    # Deduplication writes these fields. Analysis and the brief read them.
    postings: list[JobPosting]
    dedupe_report: dict[str, int]
    # Parallel fetch nodes record errors. Routing and the brief read them.
    fetch_errors: Annotated[list[str], operator.add]
    # Broadening writes these fields. Fetch routing and the brief read them.
    retry_count: int
    broaden_log: list[dict]
    # Split reserves the prompt rows and call quota consumed by the Send routing edge.
    analysis_batches: list[AnalysisBatch]
    # Parallel workers append results and diagnostics. Merge resolves them after fan-in.
    batch_features: Annotated[list[PostingFeatures], operator.add]
    batch_notes: Annotated[list[BatchNote], operator.add]
    # Merge indexes features by ID for compute_stats.
    features_by_id: dict[str, PostingFeatures]
    # Statistics writes stats. The brief node reads stats and writes brief for callers.
    stats: StatsBundle | None
    brief: Brief | None
    # Runner and graph nodes update lifecycle status. The CLI and future API read it.
    status: RunStatus
    # Runner writes the start timestamp. Progress and run notes read it.
    started_at: str
    # LLM nodes persist the cumulative call count. Subsequent LLM nodes read it.
    llm_calls: int
    # Intake writes a friendly failure message for the caller.
    error_message: str | None
    # Planning marks the intake handoff for integration checks.
    reached_plan: bool
    # Fetch nodes update the executed query ledger and count distinct successful pages.
    fetched_queries: list[SearchQuery]
    successful_pages: int
    provider_budget_exhausted: bool
    # Fetch tracks query provenance for each source and posting ID, including duplicate sightings.
    posting_scopes: dict[str, list[int]]
    # Dedupe reports counts and separates neighboring postings from the requested market.
    fetched_count: int
    removed_count: int
    relevant_count: int
    outside_market: list[JobPosting]
    # Terminal gather nodes record suggestions and whether analysis is ready.
    suggestions: list[str]
    reached_analysis: bool
    failure_code: str | None
    recoverable: bool
