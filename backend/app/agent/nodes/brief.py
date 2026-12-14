import logging
from datetime import UTC, datetime
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from app.agent.nodes.analysis import POSTINGS_JSON
from app.agent.prompts.brief import (
    BriefNarrative,
    NarrativeInsight,
    NarrativeOptions,
    pick_narrative,
)
from app.agent.state import ScoutState
from app.config import Settings
from app.errors import ConfigError, LLMOutputError
from app.models.brief import Brief, Insight, RunNotes, StatsBundle
from app.models.domain import JobPosting
from app.services.llm import CallBudget, LLMService
from app.services.render import brief_to_json, brief_to_markdown
from app.services.report_facts import build_facts, confidence, outlook_signals, recommendation_rules
from app.services.run_files import atomic_write, run_directory

logger = logging.getLogger(__name__)
EVIDENCE_MAP = TypeAdapter(dict[str, list[str]])
CAVEATS = (
    "Postings describe demand. Applicant counts, hires and time-to-fill are unknown.",
    "Adzuna provides truncated descriptions, so skill mentions can be missed.",
    "Adzuna search results lack explicit salary-period metadata, so period detection is heuristic.",
    "Salary figures use usable employer-disclosed pay. Disclosure can skew the sample.",
    "Salary ranges use midpoints. Annualization uses 2,080 hours, 260 days, 52 weeks or 12 months.",
    "Skill matching relies on posting text and can miss synonyms.",
)


def verify_audit(path: Path, stats: StatsBundle, postings: list[JobPosting]) -> None:
    saved = POSTINGS_JSON.validate_json((path / "postings.json").read_bytes())
    by_id = {row.id: row for row in saved}
    current = {row.id: row for row in postings}
    if len(by_id) != len(saved) or len(current) != len(postings) or current != by_id:
        raise ValueError("Saved postings differ from the current market sample.")
    evidence = EVIDENCE_MAP.validate_json((path / "evidence.json").read_bytes())
    if evidence != stats.evidence or any(
        len(ids) != len(set(ids)) or not by_id.keys() >= set(ids) for ids in evidence.values()
    ):
        raise ValueError("Evidence does not match the current market sample.")
    if set(evidence.get("demand.postings_n", [])) != by_id.keys() or (
        stats.demand.postings_n != len(by_id)
    ):
        raise ValueError("Demand evidence does not describe the audited market sample.")
    for key in ("last_7_days_n", "last_30_days_n", "undated_n"):
        if len(evidence.get(f"demand.{key}", [])) != getattr(stats.demand, key):
            raise ValueError("Recency evidence does not match its reported count.")
    salary_ids = set(evidence.get("compensation.usable_n", []))
    if len(salary_ids) != stats.compensation.usable_n:
        raise ValueError("Usable salary evidence does not match its reported count.")
    for stat_id in ("median", "p25", "p75"):
        if getattr(stats.compensation, stat_id) is not None and (
            not salary_ids or set(evidence.get(f"compensation.{stat_id}", [])) != salary_ids
        ):
            raise ValueError("Compensation statistic lacks usable salary evidence.")
    for group in stats.seniority_pay:
        for key in ("median", "p40", "p80"):
            if getattr(group, key) is None:
                continue
            segment = set(evidence.get(f"seniority_pay.{group.seniority}.{key}", []))
            if len(segment) != group.n or not segment <= salary_ids:
                raise ValueError("Seniority statistic lacks matching usable salary evidence.")


def run_notes(
    state: ScoutState,
    settings: Settings,
    stats: StatsBundle,
    generated_at: datetime,
    narrative_fallback: bool,
    extra: list[str],
) -> RunNotes:
    queries = state["fetched_queries"]
    source = (
        "Synthetic fixture data"
        if stats.synthetic
        else ", ".join(sorted({row.source for row in state["postings"]}))
    )
    limitations = list(CAVEATS)
    if stats.synthetic:
        limitations.insert(0, "Synthetic fixture data. This report is for demonstration only.")
    if stats.demand.postings_n < settings.target_postings:
        limitations.append(
            f"Search finished below the target of {settings.target_postings:,} postings."
        )
    if stats.compensation.predicted_n:
        limitations.append("Provider-predicted salaries were excluded from compensation estimates.")
    if narrative_fallback:
        limitations.append("Basic brief. Narrative generation fell back to deterministic wording.")
    limitations.extend(stats.compensation.limitations.values())
    for batch in state["batch_notes"]:
        if batch["fallback"]:
            limitations.append(
                f"Analysis batch {batch['index'] + 1} used fallback ({batch['fallback']})."
            )
        if batch["missing_ids"]:
            limitations.append(f"Analysis batch {batch['index'] + 1} retained uncertain results.")
    assumptions = list(state["assumptions"])
    return RunNotes(
        questions=state["questions"],
        answers=state["answers"],
        qa_log=state["qa_log"],
        broaden_level=state["retry_count"],
        broaden_log=state["broaden_log"],
        batch_notes=state["batch_notes"],
        fetch_errors=state["fetch_errors"],
        postings_fetched=state["fetched_count"],
        postings_removed=state["removed_count"],
        postings_analysed=stats.demand.postings_n,
        removal_reasons=state["dedupe_report"],
        outside_market_n=len(state["outside_market"]),
        query_count=len(queries),
        locations=list(
            dict.fromkeys(query.where or f"Country-wide ({query.country})" for query in queries)
        ),
        duration_ms=max(
            0,
            int(
                (generated_at - datetime.fromisoformat(state["started_at"])).total_seconds() * 1000
            ),
        ),
        source=source,
        narrative_fallback=narrative_fallback,
        assumptions=assumptions,
        limitations=list(dict.fromkeys([*limitations, *extra])),
    )


def brief_failure(state: ScoutState, message: str) -> dict:
    logger.warning(message, extra={"run_id": state["run_id"], "node": "finalise"})
    return {
        "status": "failed",
        "brief": None,
        "error_message": message,
        "failure_code": "report_unavailable",
        "recoverable": True,
    }


def prepare_report(state: ScoutState, stats: StatsBundle, settings: Settings):
    outlook, outlook_options = outlook_signals(stats)
    recommendation, recommendation_options = recommendation_rules(
        stats,
        state["parsed"],
        state["postings"],
        state["features_by_id"],
        settings,
    )
    demand = stats.demand.postings_n
    fixture_note = " This report uses synthetic fixtures." if stats.synthetic else ""
    options = NarrativeOptions(
        summary=(
            f"The analysis covers {demand:,} relevant postings for the requested market. "
            f"It describes the demand observed in this sample.{fixture_note}",
            f"The requested market is represented by {demand:,} relevant postings. "
            f"The results describe observed job-posting demand.{fixture_note}",
        ),
        facts=build_facts(stats),
        outlook=outlook_options,
        recommendation=recommendation_options,
        limitations=("Short posting snippets can understate some skill mentions.",),
    )
    return options, outlook, recommendation


def write_brief(state: ScoutState, settings: Settings, llm: LLMService) -> dict:
    stats = state["stats"]
    assert stats is not None
    try:
        path = run_directory(settings.data_dir, state["run_id"])
        verify_audit(path, stats, state["postings"])
    except (OSError, ValueError):
        return brief_failure(state, "The current run’s posting evidence could not be verified.")

    options, outlook, recommendation = prepare_report(state, stats, settings)
    if len(options.facts) < 4:
        return brief_failure(state, "The current run has incomplete evidence for the market brief.")
    budget = CallBudget()
    used_fallback = False
    try:
        narrative = llm.structured_call(
            options.messages(),
            BriefNarrative,
            budget=budget,
            run_id=state["run_id"],
            node="write_brief",
            validate_output=options.validate,
        )
    except (ConfigError, LLMOutputError):
        narrative = pick_narrative(options.payload())
        options.validate(narrative)
        used_fallback = True
    insights = [
        Insight(
            text=item.text,
            stat_id=item.stat_id,
            n=options.facts[item.stat_id].n,
            confidence=confidence(
                options.facts[item.stat_id].n,
                mixed=options.facts[item.stat_id].mixed,
                downgrade=item.downgrade_reason is not None,
            ),
            confidence_note=item.downgrade_reason,
            evidence_ids=stats.evidence[item.stat_id],
        )
        for item in narrative.insights
    ]
    generated_at = datetime.now(UTC)
    brief = Brief(
        brief_id=state["run_id"],
        generated_at=generated_at,
        request=state["parsed"],
        summary=narrative.summary,
        stats=stats,
        insights=insights,
        recommendation=recommendation.model_copy(
            update={"rationale": narrative.recommendation_rationale}
        ),
        outlook=outlook.model_copy(update={"reason": narrative.outlook_reason}),
        run_notes=run_notes(
            state, settings, stats, generated_at, used_fallback, narrative.limitations_extra
        ),
    )
    return {"brief": brief, "llm_calls": state["llm_calls"] + budget.calls}


def verify_brief(brief: Brief, stats: StatsBundle, state: ScoutState, settings: Settings) -> None:
    if (
        stats != brief.stats
        or not stats.demand.postings_n
        or brief.request != state["parsed"]
        or brief.brief_id != state["run_id"]
        or brief.run_notes.postings_analysed != stats.demand.postings_n
    ):
        raise ValueError("The final report does not match the computed market.")
    options, outlook, recommendation = prepare_report(state, stats, settings)
    if brief.outlook.model_dump(exclude={"reason"}) != outlook.model_dump(
        exclude={"reason"}
    ) or brief.recommendation.model_dump(exclude={"rationale"}) != recommendation.model_dump(
        exclude={"rationale"}
    ):
        raise ValueError("The final report does not match the computed recommendations or outlook.")
    options.validate(
        BriefNarrative(
            summary=brief.summary,
            insights=[
                NarrativeInsight(
                    stat_id=row.stat_id, text=row.text, downgrade_reason=row.confidence_note
                )
                for row in brief.insights
            ],
            outlook_reason=brief.outlook.reason,
            recommendation_rationale=brief.recommendation.rationale,
        )
    )
    facts = options.facts
    for row in brief.insights:
        fact = facts.get(row.stat_id)
        if (
            fact is None
            or row.text not in fact.sentences
            or row.n != fact.n
            or row.evidence_ids != stats.evidence.get(row.stat_id)
            or row.confidence
            != confidence(
                fact.n,
                mixed=fact.mixed,
                downgrade=row.confidence_note is not None,
            )
        ):
            raise ValueError("The final report contains an unverified insight.")
    if any(
        key not in stats.evidence
        for key in (*brief.recommendation.salary_stat_ids, *brief.outlook.stat_ids)
    ):
        raise ValueError("The final report references unknown evidence.")


def save_reports(path: Path, json_output: str, markdown: str) -> None:
    json_path = path / "brief.json"
    was_present = json_path.exists()
    atomic_write(json_path, json_output.encode())
    try:
        atomic_write(path / "brief.md", markdown.encode())
    except OSError:
        if not was_present:
            json_path.unlink(missing_ok=True)
        raise


def finalise(state: ScoutState, settings: Settings, *, persist: bool = True) -> dict:
    candidate, stats = state["brief"], state["stats"]
    if candidate is None or stats is None:
        return brief_failure(state, "The completed market brief was unavailable.")
    try:
        path = run_directory(settings.data_dir, state["run_id"])
        brief = Brief.model_validate_json(brief_to_json(candidate))
        verify_brief(brief, stats, state, settings)
        json_output = brief_to_json(brief)
        verify_audit(path, stats, state["postings"])
        markdown = brief_to_markdown(brief)
        if persist:
            save_reports(path, json_output, markdown)
    except (OSError, ValidationError, ValueError):
        return brief_failure(state, "The validated market brief could not be saved.")
    return {"status": "completed", "brief": brief}
