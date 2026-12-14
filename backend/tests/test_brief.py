import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from langchain_core.exceptions import OutputParserException
from pydantic import ValidationError

from app.agent.graph import IntakeRunner
from app.agent.nodes.analysis import save_evidence
from app.agent.nodes.brief import finalise, verify_audit, write_brief
from app.agent.prompts.brief import BriefNarrative, NarrativeOptions, pick_narrative
from app.config import Settings
from app.models.brief import Brief, DemandStats, SalaryBand
from app.models.domain import ClarifyAnswers, JobPosting, ParsedRequest, PostingFeatures
from app.services.llm import FakeLLM, LLMService, StructuredOutputRejected
from app.services.render import brief_to_markdown
from app.services.report_facts import build_facts, confidence, outlook_signals, recommendation_rules
from app.services.run_files import atomic_write
from app.services.statistics import compute_statistics
from app.tools.providers import ProviderPage, ProviderRouter

AS_OF = datetime(2026, 12, 14, 8, tzinfo=UTC)
SCOPE = ParsedRequest(role="Backend Engineer", city="Bengaluru", country_code="IN", currency="INR")
GOLDEN = Path(__file__).parent / "fixtures" / "brief" / "tiny.md"


def settings(tmp_path, **kwargs):
    return Settings(
        _env_file=None,
        data_dir=tmp_path,
        use_fixtures=True,
        use_fake_llm=True,
        fallback_provider="none",
        langsmith_tracing=False,
        **kwargs,
    )


def rows_and_features(n, *, salaries=0, mixed=False):
    rows = [
        JobPosting(
            id=f"job-{i:03d}",
            source="test:fixture",
            title="Senior Backend Engineer",
            company=f"Firm {i // 2}",
            location_text="Bengaluru",
            country_code="IN",
            created_at=AS_OF - timedelta(days=i % 15),
            category="Engineering" if i % 2 else "IT",
            salary_min=800_000 + 10_000 * i if i < salaries else None,
            salary_currency="INR",
        )
        for i in range(n)
    ]
    features = {
        row.id: PostingFeatures(
            posting_id=row.id,
            is_relevant=True,
            relevance_reason="Requested role.",
            seniority="senior",
            work_mode="remote" if i % 2 else "hybrid",
            skills=["SQL", "PostgreSQL"] if mixed else ["SQL"],
        )
        for i, row in enumerate(rows)
    }
    return rows, features


def make_state(tmp_path, *, n=5, salaries=0, mixed=False, scope=SCOPE):
    rows, features = rows_and_features(n, salaries=salaries, mixed=mixed)
    stats = compute_statistics(rows, features, scope, AS_OF, synthetic=True)
    state = {
        "run_id": "report-test",
        "parsed": scope,
        "postings": rows,
        "stats": stats,
        "features_by_id": features,
        "started_at": AS_OF.isoformat(),
        "llm_calls": 0,
        "questions": [],
        "answers": None,
        "qa_log": [],
        "batch_notes": [],
        "broaden_log": [],
        "retry_count": 0,
        "fetch_errors": [],
        "assumptions": [],
        "dedupe_report": {},
        "outside_market": [],
        "removed_count": 0,
        "fetched_count": n,
        "fetched_queries": [],
        "status": "running",
    }
    save_evidence(tmp_path, state["run_id"], rows, stats.evidence)
    return state


def test_validation_matches_claim_to_specific_stat_and_units(tmp_path):
    state = make_state(tmp_path, n=50, salaries=9, mixed=True)
    facts = build_facts(state["stats"])
    options = NarrativeOptions(
        ("A. B.", "B. A."),
        facts,
        ("Demand proxy.", "Posting proxy."),
        ("Usable pay.", "Observed pay."),
        (),
    )
    draft = pick_narrative(options.payload())
    options.validate(draft)

    # These counts are identical but refer to different measures.
    from app.agent.prompts.brief import NarrativeInsight

    total = NarrativeInsight(
        stat_id="demand.postings_n", text=facts["demand.postings_n"].sentences[0]
    )
    previous = draft.insights[0]
    draft.insights[0] = total
    original = total.text
    assert state["stats"].demand.postings_n == state["stats"].demand.last_30_days_n
    total.text = facts["demand.last_30_days_n"].sentences[0]
    with pytest.raises(StructuredOutputRejected, match="text for its stat_id"):
        options.validate(draft)
    total.text = original
    total.stat_id = "made.up"
    with pytest.raises(StructuredOutputRejected, match="stat_id"):
        options.validate(draft)
    total.stat_id = "demand.postings_n"
    draft.insights[0] = previous

    pay = next(item for item in draft.insights if item.stat_id == "compensation.median")
    exact = pay.text
    for wrong in (
        exact.replace("840,000", "999,000"),
        exact.replace("INR", "EUR"),
        exact.replace("per year", "per month"),
        exact.replace("median", "maximum"),
        exact + " Candidate supply is growing.",
    ):
        assert wrong != exact
        pay.text = wrong
        with pytest.raises(StructuredOutputRejected):
            options.validate(draft)
    pay.text = "The median of usable pay is ₹8.4 lakh per year."
    options.validate(draft)
    leading = next(item for item in draft.insights if item.stat_id == "skills.0.share")
    exact = leading.text
    for wrong in (exact.replace("PostgreSQL", "Java"), exact.replace("%", " postings")):
        assert wrong != exact
        leading.text = wrong
        with pytest.raises(StructuredOutputRejected):
            options.validate(draft)


def test_usable_pay_and_mixed_evidence_determine_confidence(tmp_path):
    state = make_state(tmp_path, n=60, salaries=9, mixed=True)
    config = settings(tmp_path)
    result = write_brief(state, config, LLMService(config))["brief"]
    by_id = {item.stat_id: item for item in result.insights}
    assert by_id["demand.last_30_days_n"].confidence == "High"
    assert by_id["skills.0.share"].confidence == "Medium"
    assert by_id["compensation.median"].confidence == "Low"
    assert by_id["compensation.median"].n == 9
    assert len(by_id["compensation.median"].evidence_ids) == 9
    assert result.recommendation.salary_band is None
    assert [confidence(n) for n in (0, 19, 20, 49, 50)] == [
        "Low",
        "Low",
        "Medium",
        "Medium",
        "High",
    ]
    assert confidence(50, mixed=True, downgrade=True) == "Low"


@pytest.mark.parametrize(
    ("n", "concentration", "old", "dispersion", "rating"),
    [
        (19, 1.0, True, True, "Competitive"),
        (20, 0.0, False, False, "Favourable"),
        (49, 0.65, False, False, "Favourable"),
        (50, 0.65, False, False, "Competitive"),
        (149, 0.65, True, False, "Competitive"),
        (150, 0.65, True, False, "Hard to fill"),
        (150, 0.6499, True, False, "Competitive"),
        (150, 0.6499, True, True, "Hard to fill"),
    ],
)
def test_outlook_rubric_boundaries(tmp_path, n, concentration, old, dispersion, rating):
    stats = make_state(tmp_path, n=20)["stats"]
    stats.demand = DemandStats(
        postings_n=n,
        last_7_days_n=0,
        last_30_days_n=n - (n * 2 // 5) if old else n,
        undated_n=0,
    )
    stats.top_employers_share = concentration
    stats.compensation = stats.compensation.model_copy(
        update={
            "median": 100,
            "p25": 80,
            "p75": 120 if dispersion else 119.9,
            "usable_n": 20,
        }
    )
    outlook, _ = outlook_signals(stats)
    assert outlook.rating == rating
    assert "proxy" in outlook.reason
    if n < 20:
        assert "thin" in outlook.reason


def test_recommendation_seniority_percentiles_and_share_thresholds(tmp_path):
    scope = SCOPE.model_copy(update={"seniority": "senior"})
    state = make_state(tmp_path, n=20, salaries=15, scope=scope)
    stats = state["stats"]
    stats.skills[0].share = 0.4
    stats.skills += [
        stats.skills[0].model_copy(update={"name": "Go", "share": 0.15}),
        stats.skills[0].model_copy(update={"name": "Rust", "share": 0.149}),
    ]
    result, _ = recommendation_rules(
        stats,
        scope,
        state["postings"],
        state["features_by_id"],
        settings(tmp_path),
    )
    group = stats.seniority_pay[0]
    assert (group.p40, group.p80) == (856_000, 912_000)
    assert result.job_title == "Senior Backend Engineer"
    assert result.salary_band == SalaryBand(minimum=900_000, maximum=900_000)
    assert result.salary_stat_ids == ["seniority_pay.senior.p40", "seniority_pay.senior.p80"]
    assert result.must_have_skills == ["SQL"]
    assert result.nice_to_have_skills == ["Go"]
    with pytest.raises(ValidationError):
        SalaryBand(minimum=10, maximum=1)


class NarrativeFailures(FakeLLM):
    def __init__(self, scenarios):
        super().__init__()
        self.scenarios = iter(scenarios)

    def invoke(self, kind, messages, schema):
        draft = super().invoke(kind, messages, schema)
        if schema is not BriefNarrative:
            return draft
        scenario = next(self.scenarios, "correct")
        if scenario == "mismatched":
            draft.insights[0].text = "The sample contains 900 relevant postings."
        elif scenario == "invalid_schema":
            schema.model_validate(draft.model_dump() | {"outlooks": ["A", "B"]})
        elif scenario == "malformed":
            raise OutputParserException("Invalid structured response.")
        elif scenario == "downgrade":
            draft.insights[0].downgrade_reason = "Evidence is mixed."
        return draft


def test_narrative_retry_feedback_and_configured_fallback(tmp_path):
    state = make_state(tmp_path)
    config = settings(tmp_path)
    fake = NarrativeFailures(["mismatched", "invalid_schema", "malformed", "correct"])
    result = write_brief(state, config, LLMService(config, fake=fake))
    assert result["llm_calls"] == 4
    assert [kind for kind, _, _ in fake.calls] == ["main", "main", "main", "fallback"]
    assert "insights[0].text for its stat_id" in fake.calls[1][-1][-1].text
    assert not result["brief"].run_notes.narrative_fallback
    assert finalise({**state, **result}, config)["status"] == "completed"


def test_deterministic_report_when_main_and_fallback_fail(tmp_path):
    state = make_state(tmp_path)
    config = settings(tmp_path)
    fake = NarrativeFailures(["malformed"] * 4)
    draft = write_brief(state, config, LLMService(config, fake=fake))
    assert draft["brief"].run_notes.narrative_fallback
    assert draft["llm_calls"] == 4
    result = finalise({**state, **draft}, config)
    assert result["status"] == "completed"
    assert all(item.confidence == "Low" for item in result["brief"].insights)
    path = tmp_path / "runs" / state["run_id"]
    assert "Basic brief" in (path / "brief.md").read_text()
    assert result["brief"].recommendation.salary_band is None


def test_model_can_only_downgrade_confidence(tmp_path):
    state = make_state(tmp_path, n=50)
    config = settings(tmp_path)
    fake = NarrativeFailures(["downgrade"])
    brief = write_brief(state, config, LLMService(config, fake=fake))["brief"]
    assert brief.insights[0].stat_id == "skills.0.share"
    assert brief.insights[0].confidence == "Medium"
    with pytest.raises(ValidationError):
        type(
            pick_narrative(
                {
                    "summary": ["a"],
                    "facts": {
                        key: fact.sentences for key, fact in build_facts(state["stats"]).items()
                    },
                    "outlook_reason": ["b"],
                    "recommendation_rationale": ["c"],
                }
            ).insights[0]
        ).model_validate({"stat_id": "s", "text": "t", "confidence": "High"})


def test_audit_requires_same_run_postings_and_current_evidence(tmp_path):
    state = make_state(tmp_path)
    config = settings(tmp_path)
    folder = tmp_path / "runs" / state["run_id"]
    stats = state["stats"]
    stats.evidence["demand.postings_n"][0] = "another-run-id"
    (folder / "evidence.json").write_text(json.dumps(stats.evidence))
    with pytest.raises(ValueError, match="Evidence does not match"):
        verify_audit(folder, stats, state["postings"])
    fake = NarrativeFailures([])
    result = write_brief(state, config, LLMService(config, fake=fake))
    assert result["status"] == "failed" and not result["brief"] and not fake.calls
    assert not (folder / "brief.json").exists()


def test_io_failure_prevents_completed_status(tmp_path, monkeypatch):
    state = make_state(tmp_path)
    config = settings(tmp_path)
    draft = write_brief(state, config, LLMService(config))

    def disk_error(path, data):
        if path.name == "brief.md":
            raise OSError("Disk unavailable.")
        atomic_write(path, data)

    monkeypatch.setattr("app.agent.nodes.brief.atomic_write", disk_error)
    result = finalise({**state, **draft}, config)
    assert result["status"] == "failed" and result["recoverable"]
    assert result["brief"] is None
    assert not (tmp_path / "runs/report-test/brief.json").exists()


def golden_brief(tmp_path):
    state = make_state(tmp_path)
    config = settings(tmp_path)
    brief = write_brief(state, config, LLMService(config))["brief"]
    return (
        brief.model_copy(
            update={
                "generated_at": AS_OF,
                "run_notes": brief.run_notes.model_copy(update={"duration_ms": 250}),
            }
        ),
        state,
        config,
    )


def test_json_and_markdown_golden(tmp_path):
    brief, state, config = golden_brief(tmp_path)
    result = finalise({**state, "brief": brief}, config)
    assert result["status"] == "completed"
    folder = tmp_path / "runs" / state["run_id"]
    saved = Brief.model_validate_json((folder / "brief.json").read_bytes())
    markdown = (folder / "brief.md").read_text()
    assert saved == brief
    assert markdown == GOLDEN.read_text() == brief_to_markdown(saved) + "\n"
    assert all(insight.text in markdown for insight in saved.insights)
    assert saved.recommendation.salary_reason in markdown


class FixtureProvider:
    async def search(self, query):
        source, _ = rows_and_features(20, salaries=20)
        market = "Houston" if query.country == "us" else "Bengaluru"
        rows = [
            posting.model_copy(
                update={
                    "title": query.what,
                    "location_text": market,
                    "country_code": query.country.upper(),
                    "company": f"Firm {index}",
                    "salary_currency": "USD" if query.country == "us" else "INR",
                    "salary_min": 90_000 if query.country == "us" else posting.salary_min,
                }
            )
            for index, posting in enumerate(source)
        ]
        return ProviderPage(rows, len(rows), query.page, False, [])


def test_complete_graph_preserves_clarification_and_broadening(tmp_path):
    config = settings(tmp_path)
    runner = IntakeRunner(config, router=ProviderRouter(FixtureProvider()))
    paused = runner.start("answered", "Engineer, Texas")
    assert paused["status"] == "needs_input"
    result = runner.resume(
        "answered",
        ClarifyAnswers(answers={"role": "Software Engineer", "location": "Houston"}),
    )
    assert result["status"] == "completed"
    brief = result["brief"]
    notes = brief.run_notes
    assert notes.questions and notes.answers and notes.qa_log
    assert notes.qa_log[0].answer == "Software Engineer"
    assert notes.broaden_log and notes.broaden_level == 2
    assert notes.batch_notes
    assert "Synthetic fixture data" in notes.source
    assert (tmp_path / "runs/answered/brief.json").exists()


def test_empty_market_does_not_write_reports(tmp_path):
    class EmptyProvider:
        async def search(self, query):
            return ProviderPage([], 0, query.page, False, [])

    config = settings(tmp_path)
    runner = IntakeRunner(config, router=ProviderRouter(EmptyProvider()))
    state = runner.start("empty-market", "Backend Engineer, Bangalore")
    assert state["status"] == "insufficient_data" and state["brief"] is None
    assert not (tmp_path / "runs/empty-market/brief.json").exists()
    assert not (tmp_path / "runs/empty-market/brief.md").exists()


def test_final_validation_rejects_tampered_narrative(tmp_path):
    brief, state, config = golden_brief(tmp_path)
    brief.summary = "Candidate supply rose by 30%."
    assert finalise({**state, "brief": brief}, config)["status"] == "failed"
    assert not (tmp_path / "runs/report-test/brief.json").exists()


def test_outlook_values_and_employer_support(tmp_path):
    state = make_state(tmp_path, n=60, salaries=20)
    stats = state["stats"]
    outlook, _ = outlook_signals(stats)
    assert "60 relevant postings" in outlook.reason
    brief = write_brief(state, settings(tmp_path), LLMService(settings(tmp_path)))["brief"]
    employer = next(item for item in brief.insights if item.stat_id == "employers.0.share")
    assert employer.n == len(employer.evidence_ids) == 2
    assert "2 of 60" in employer.text
    assert employer.confidence == "Low"
    ids = {item.stat_id for item in brief.insights}
    assert not {"demand.last_7_days_n", "demand.last_30_days_n"} <= ids or (
        stats.demand.last_7_days_n != stats.demand.last_30_days_n
    )
