import json
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from app.models.brief import (
    Brief,
    CompStats,
    DemandStats,
    EmployerStat,
    HiringOutlook,
    HistogramBin,
    Insight,
    Recommendation,
    RunNotes,
    SeniorityPay,
    SkillStat,
    StatsBundle,
    WorkModeShare,
)
from app.models.domain import (
    Ambiguity,
    ClarifyAnswers,
    ClarifyOption,
    ClarifyQuestion,
    JobPosting,
    NormalisedSalary,
    ParsedRequest,
    PostingFeatures,
    SearchPlan,
    SearchQuery,
)
from app.models.events import RunEvent, RunStatus, Step
from app.scripts import export_schemas

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
AMBIGUITY = Ambiguity(
    field="role", reason="The title could fit several fields.", severity="blocking"
)
REQUEST = ParsedRequest(
    role="Engineer", location_text="Texas", country_code="US", ambiguities=[AMBIGUITY]
)
OPTION = ClarifyOption(value="software", label="Software engineering")
QUESTION = ClarifyQuestion(id="q1", field="role", title="What type of engineer?", options=[OPTION])
ANSWERS = ClarifyAnswers(answers={"q1": "software"})
QUERY = SearchQuery(what="software engineer")
PLAN = SearchPlan(
    title_variants=["Software Engineer"],
    location="Austin",
    country_code="US",
    max_days_old=30,
    target_postings=300,
    queries=[QUERY],
    rationale="Use the clarified title.",
)
POSTING = JobPosting(
    id="example-1",
    source="fixture",
    title="Software Engineer",
    company="Sample employer",
    created_at=NOW,
    salary_min=80_000,
    salary_max=100_000,
    salary_currency="USD",
)
SALARY = NormalisedSalary(
    annual_min=80_000,
    annual_max=100_000,
    annual_mid=90_000,
    currency="USD",
    period_detected="annual",
)
FEATURES = PostingFeatures(
    posting_id=POSTING.id,
    is_relevant=True,
    relevance_reason="Matches role and city",
    seniority="mid",
    work_mode="hybrid",
    skills=["Postgres"],
)
DEMAND = DemandStats(postings_n=1, last_7_days_n=1, last_30_days_n=1, undated_n=0)
BIN = HistogramBin(lower=80_000, upper=100_000, count=1)
COMP = CompStats(
    median=90_000,
    p25=90_000,
    p75=90_000,
    disclosed_n=1,
    disclosure_rate=1,
    histogram=[BIN],
    currency="USD",
    period="annual",
)
SKILL = SkillStat(name="PostgreSQL", count=1, share=1)
EMPLOYER = EmployerStat(name="Sample employer", count=1)
SENIORITY = SeniorityPay(seniority="mid", median=90_000, n=1, currency="USD", period="annual")
WORK_MODE = WorkModeShare(work_mode="hybrid", count=1, share=1)
STATS = StatsBundle(
    demand=DEMAND,
    compensation=COMP,
    skills=[SKILL],
    employers=[EMPLOYER],
    seniority_pay=[SENIORITY],
    work_modes=[WORK_MODE],
    evidence={"comp.median": [POSTING.id]},
)
INSIGHT = Insight(
    text="The only disclosed salary has a midpoint of $90,000.",
    confidence="Low",
    n=1,
    stat_id="comp.median",
    evidence_ids=[POSTING.id],
)
RECOMMENDATION = Recommendation(
    job_title="Software Engineer",
    salary_min=None,
    salary_max=None,
    currency="USD",
    period="annual",
    top_skills=["PostgreSQL"],
)
OUTLOOK = HiringOutlook(
    rating="Competitive", reason="Very limited evidence signals some competition."
)
NOTES = RunNotes(
    questions=[QUESTION],
    answers=ANSWERS,
    postings_analysed=1,
    assumptions=[],
    limitations=["One-posting fixture."],
    broaden_level=2,
)
BRIEF = Brief(
    brief_id="brief-1",
    generated_at=NOW,
    request=REQUEST,
    summary="One software role was observed. The sample is too small for firm conclusions.",
    stats=STATS,
    insights=[INSIGHT],
    recommendation=RECOMMENDATION,
    outlook=OUTLOOK,
    run_notes=NOTES,
)

EVENT_DATA = {
    "run.started": {"started_at": NOW.isoformat()},
    "recap": {"tokens": [{"key": "role", "label": "Software Engineer", "known": True}]},
    "step.update": {"step": "understand", "status": "done", "detail": "Request parsed."},
    "progress": {"percent": 25, "step_index": 2, "elapsed_ms": 500},
    "feed": {"t": "00:21", "text": "Search plan is ready."},
    "broadening": {"attempt": 2, "of": 3, "reason": "Few matches.", "added": ["Wider metro"]},
    "interrupt.clarify": {
        "questions": [QUESTION.model_dump(mode="json")],
        "parsed_so_far": REQUEST.model_dump(mode="json"),
        "original_text": "Engineer, Texas",
    },
    "run.completed": {"brief_id": "brief-1"},
    "run.insufficient_data": {
        "message": "Only one posting.",
        "suggestions": ["Widen the location."],
    },
    "run.failed": {"code": "provider_timeout", "message": "Please retry.", "recoverable": True},
    "run.cancelled": {},
}
ADAPTER = TypeAdapter(RunEvent)


@pytest.mark.parametrize(
    "model",
    [
        AMBIGUITY,
        REQUEST,
        OPTION,
        QUESTION,
        ANSWERS,
        QUERY,
        PLAN,
        POSTING,
        SALARY,
        FEATURES,
        DEMAND,
        BIN,
        COMP,
        SKILL,
        EMPLOYER,
        SENIORITY,
        WORK_MODE,
        STATS,
        INSIGHT,
        RECOMMENDATION,
        OUTLOOK,
        NOTES,
        BRIEF,
    ],
    ids=lambda model: type(model).__name__,
)
def test_model_round_trip(model: BaseModel) -> None:
    assert type(model).model_validate_json(model.model_dump_json()) == model
    assert all(field.description for field in type(model).model_fields.values())


@pytest.mark.parametrize("event_type", EVENT_DATA)
def test_run_event_round_trip(event_type: str) -> None:
    event = ADAPTER.validate_python(
        {
            "type": event_type,
            "run_id": "run-1",
            "seq": 1,
            "ts": NOW.isoformat(),
            **EVENT_DATA[event_type],
        }
    )
    assert ADAPTER.validate_json(ADAPTER.dump_json(event)) == event
    assert all(field.description for field in type(event).model_fields.values())


@pytest.mark.parametrize(
    "event",
    [
        {"type": "needs_input"},
        {"type": "run.cancelled", "message": "Unexpected field."},
        {"type": "step.update", "step": "research", "status": "active", "detail": ""},
        {"type": "progress", "percent": 101, "step_index": 1, "elapsed_ms": 0},
        {"type": "progress", "percent": 100, "step_index": 7, "elapsed_ms": 0},
        {"type": "broadening", "attempt": 2, "of": 4, "reason": "Few matches.", "added": []},
    ],
)
def test_rejects_out_of_contract_event(event: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ADAPTER.validate_python({"run_id": "run-1", "seq": 1, "ts": NOW, **event})


def test_run_statuses_and_steps_match_contract() -> None:
    assert get_args(Step) == ("understand", "plan", "fetch", "dedupe", "analyse", "report")
    assert get_args(RunStatus) == (
        "running",
        "needs_input",
        "completed",
        "insufficient_data",
        "failed",
        "cancelled",
    )


def test_relevance_reason_word_limit() -> None:
    data = FEATURES.model_dump()
    data["relevance_reason"] = (
        "one two three four five six seven eight nine ten eleven twelve thirteen"
    )
    with pytest.raises(ValidationError, match="12 words"):
        PostingFeatures.model_validate(data)


def test_schema_export_matches_checked_in_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    committed = export_schemas.REPO_ROOT / "docs/schemas"
    monkeypatch.setattr(export_schemas, "REPO_ROOT", tmp_path)
    export_schemas.main()
    exported = tmp_path / "docs/schemas"

    for name in ("brief.json", "clarify_question.json", "run_event.json"):
        assert (exported / name).read_bytes() == (committed / name).read_bytes()

    schema = json.loads((exported / "run_event.json").read_text(encoding="utf-8"))
    assert schema["discriminator"]["propertyName"] == "type"
    assert set(schema["discriminator"]["mapping"]) == set(EVENT_DATA)
