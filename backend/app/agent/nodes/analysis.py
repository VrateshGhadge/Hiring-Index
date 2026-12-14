import json
import logging
import re
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import BoundedSemaphore

from langgraph.config import get_stream_writer
from langgraph.types import Overwrite
from pydantic import TypeAdapter

from app.agent.nodes.search import SYNONYMS, clearly_off_target
from app.agent.prompts.analysis import (
    BatchExtraction,
    PostingInput,
    extraction_messages,
    posting_input,
)
from app.agent.state import AnalysisBatch, ScoutState
from app.config import Settings
from app.errors import ConfigError, LLMOutputError
from app.models.domain import JobPosting, ParsedRequest, PostingFeatures
from app.services.dedupe import dedupe_postings
from app.services.llm import CallBudget, LLMService
from app.services.skills import corroborated_skills, known_skills
from app.services.statistics import compute_statistics

logger = logging.getLogger(__name__)
# Leave headroom within the shared input cap and the existing 1,800-token output cap.
MAX_BATCH_BYTES = 10_800
MAX_BATCH_ROWS = 16
MAX_ANALYSIS_ATTEMPTS = 72
POSTINGS_JSON = TypeAdapter(list[JobPosting])
SENIORITY = {
    "lead": r"\b(?:lead|staff|principal|director|head of)\b",
    "senior": r"\b(?:senior|sr\.?)\b",
    "mid": r"\b(?:mid[- ]level|intermediate)\b",
    "entry": r"\b(?:junior|jr\.?|entry[- ]level|graduate|intern)\b",
}
MODES = {
    "onsite": r"\b(?:on[- ]site|in[- ]office)\b",
    "hybrid": r"\bhybrid\b",
    "remote": r"\b(?:remote|work from home)\b",
}


def input_size(scope: ParsedRequest, rows: list[PostingInput]) -> int:
    return sum(len(message.text.encode()) for message in extraction_messages(scope, rows))


def chunk_rows(
    scope: ParsedRequest,
    rows: list[PostingInput],
    max_rows: int,
) -> Iterator[list[PostingInput]]:
    batch: list[PostingInput] = []
    for row in rows:
        candidate = [*batch, row]
        if batch and (len(candidate) > max_rows or input_size(scope, candidate) > MAX_BATCH_BYTES):
            yield batch
            batch = []
        batch.append(row)
    if batch:
        yield batch


def split_batches(state: ScoutState, settings: Settings) -> dict:
    scope = state["parsed"]
    # Long user data must leave room for the posting blocks.
    scope = scope.model_copy(
        update={
            "role": (scope.role or "")[:180],
            "title_variants": [title[:180] for title in scope.title_variants[:4]],
        }
    )
    deduped, _, _ = dedupe_postings(state["postings"])
    by_id: dict[str, JobPosting] = {}
    for posting in deduped:
        by_id.setdefault(posting.id, posting)
    postings = list(by_id.values())
    duplicates = len(state["postings"]) - len(postings)
    inputs = [
        posting_input(row, min(800, settings.posting_description_max_chars)) for row in postings
    ]
    batches = list(chunk_rows(scope, inputs, min(settings.batch_size, MAX_BATCH_ROWS)))
    quotient, extra = divmod(MAX_ANALYSIS_ATTEMPTS, max(len(batches), 1))
    jobs: list[AnalysisBatch] = [
        {
            "run_id": state["run_id"],
            "index": index,
            "scope": scope,
            "rows": rows,
            "quota": min(4, quotient + (index < extra)),
        }
        for index, rows in enumerate(batches)
    ]
    assumptions = list(state["assumptions"])
    if duplicates:
        assumptions.append(
            f"Removed {duplicates} duplicate postings or colliding IDs before analysis."
        )
    return {
        "analysis_batches": jobs,
        "postings": postings,
        "removed_count": state["removed_count"] + duplicates,
        "assumptions": assumptions,
        "reached_analysis": True,
    }


def mode_in(text: str) -> str:
    modes = [
        mode
        for mode, pattern in MODES.items()
        if re.search(pattern, text, re.IGNORECASE)
        and not re.search(r"\b(?:no|not)\s+" + pattern, text, re.IGNORECASE)
    ]
    return modes[0] if len(modes) == 1 else "any"


def title_seniority(title: str) -> str:
    return next(
        (level for level, pattern in SENIORITY.items() if re.search(pattern, title, re.IGNORECASE)),
        "any",
    )


def fallback_feature(row: PostingInput, scope: ParsedRequest) -> PostingFeatures:
    text = f"{row.title}\n{row.description}"
    seniority, mode = title_seniority(row.title), mode_in(text)
    mismatch = (scope.seniority != "any" and seniority not in {"any", scope.seniority}) or (
        scope.work_mode != "any" and mode not in {"any", scope.work_mode}
    )
    role = scope.role or ""
    titles = [
        title
        for title in [role, *scope.title_variants, *SYNONYMS.get(role.casefold(), [])]
        if title
    ]
    off_target = clearly_off_target(row.title, titles)
    if off_target:
        reason = "Posting title is outside the requested role."
    elif mismatch:
        reason = "Explicit level or work mode conflicts."
    else:
        reason = "Uncertain: retained after deterministic title and work-mode checks."
    return PostingFeatures(
        posting_id=row.id,
        is_relevant=not (mismatch or off_target),
        relevance_reason=reason,
        seniority=seniority,
        work_mode=mode,
        skills=sorted(known_skills(text))[:12],
    )


def index_results(
    output: BatchExtraction,
    rows: list[PostingInput],
    scope: ParsedRequest,
) -> tuple[dict[str, PostingFeatures], int]:
    expected = {row.id: row for row in rows}
    results = {}
    discarded = 0
    for feature in output.features:
        row = expected.get(feature.posting_id)
        if row is None or feature.posting_id in results:
            discarded += 1
            continue
        if not re.search(r"[A-Za-z]{2}", row.description):
            results[row.id] = fallback_feature(row, scope)
            continue
        text = f"{row.title}\n{row.description}"
        level = title_seniority(row.title)
        work_mode = mode_in(text)
        if (
            level == "any"
            and feature.seniority in SENIORITY
            and re.search(
                SENIORITY[feature.seniority],
                row.description,
                re.IGNORECASE,
            )
        ):
            level = feature.seniority
        uncertain = feature.relevance_reason.casefold().startswith("uncertain") or (
            feature.is_relevant
            and (
                (scope.seniority != "any" and level == "any")
                or (scope.work_mode != "any" and work_mode == "any")
            )
        )
        conflicts = (scope.seniority != "any" and level not in {"any", scope.seniority}) or (
            scope.work_mode != "any" and work_mode not in {"any", scope.work_mode}
        )
        reason = feature.relevance_reason
        relevant = feature.is_relevant
        if conflicts:
            reason, relevant = "Explicit level or work mode conflicts.", False
        elif uncertain:
            reason, relevant = "Uncertain: retained with incomplete relevance evidence.", True
        results[row.id] = feature.model_copy(
            update={
                "skills": corroborated_skills(feature.skills, text),
                "seniority": level,
                "work_mode": work_mode,
                "is_relevant": relevant,
                "relevance_reason": reason,
            }
        )
    return results, discarded


def analyse_batch(batch: AnalysisBatch, llm: LLMService, limiter: BoundedSemaphore) -> dict:
    rows = batch["rows"]
    quota = batch["quota"]
    budget = CallBudget(soft_limit=quota, hard_limit=quota)
    scope = batch["scope"]
    fallback = None
    discarded = 0
    missing_ids = []
    indexed = {}
    with limiter:
        if not quota or input_size(scope, rows) > MAX_BATCH_BYTES:
            fallback = "model budget exhausted" if not quota else "posting exceeds context budget"
        else:
            try:
                result = llm.structured_call(
                    extraction_messages(scope, rows),
                    BatchExtraction,
                    kind="fast",
                    retries=int(quota >= 3),
                    budget=budget,
                    run_id=batch["run_id"],
                    node="analyse_batch",
                )
                indexed, discarded = index_results(result, rows, scope)
            except (ConfigError, LLMOutputError) as error:
                fallback = error.code
            if fallback is None:
                missing = [row for row in rows if row.id not in indexed]
                if missing and budget.calls < quota:
                    try:
                        repaired = llm.structured_call(
                            extraction_messages(scope, missing),
                            BatchExtraction,
                            kind="fast",
                            retries=0,
                            budget=budget,
                            run_id=batch["run_id"],
                            node="analyse_batch",
                            allow_fallback=False,
                        )
                        additions, extras = index_results(repaired, missing, scope)
                        indexed.update(additions)
                        discarded += extras
                    except (ConfigError, LLMOutputError) as error:
                        fallback = f"missing ID retry: {error.code}"
                for row in missing:
                    if row.id not in indexed:
                        missing_ids.append(row.id)
                        indexed[row.id] = PostingFeatures(
                            posting_id=row.id,
                            is_relevant=True,
                            seniority="any",
                            work_mode="any",
                            skills=[],
                            relevance_reason="Uncertain: model returned no result.",
                        )
        if not indexed and fallback:
            indexed = {row.id: fallback_feature(row, scope) for row in rows}

    features = list(indexed.values())
    get_stream_writer()(
        {
            "type": "feed",
            "t": "now",
            "text": f"Analysis batch {batch['index'] + 1}: processed {len(features)} postings"
            + (" with a fallback." if fallback or missing_ids else "."),
        }
    )
    return {
        "batch_features": features,
        "batch_notes": [
            {
                "index": batch["index"],
                "model_calls": budget.calls,
                "fallback": fallback,
                "missing_ids": missing_ids,
                "discarded_entries": discarded,
                "uncertain_ids": [
                    feature.posting_id
                    for feature in features
                    if feature.relevance_reason.startswith("Uncertain:")
                ],
            }
        ],
    }


def merge_features(state: ScoutState) -> dict:
    by_id: dict[str, PostingFeatures] = {}
    for feature in state["batch_features"]:
        by_id.setdefault(feature.posting_id, feature)
    postings = [row for row in state["postings"] if by_id[row.id].is_relevant]
    off_target = len(state["postings"]) - len(postings)
    notes = sorted(state["batch_notes"], key=lambda note: note["index"])
    assumptions = list(state["assumptions"])
    for note in notes:
        prefix = f"Analysis batch {note['index'] + 1}"
        if note["fallback"]:
            assumptions.append(f"{prefix} used fallback ({note['fallback']}).")
        if note["missing_ids"]:
            assumptions.append(
                f"{prefix} retained {len(note['missing_ids'])} missing IDs as uncertain."
            )
        if note["discarded_entries"]:
            assumptions.append(
                f"{prefix} ignored {note['discarded_entries']} extra or duplicate entries."
            )
    uncertain = sum(len(note["uncertain_ids"]) for note in notes)
    if uncertain:
        assumptions.append(f"{uncertain} postings had uncertain relevance judgments.")
    return {
        "batch_features": Overwrite(list(by_id.values())),
        "features_by_id": by_id,
        "postings": postings,
        "relevant_count": len(postings),
        "removed_count": state["removed_count"] + off_target,
        "dedupe_report": {**state["dedupe_report"], "analysis_off_target": off_target},
        "llm_calls": state["llm_calls"] + sum(note["model_calls"] for note in notes),
        "assumptions": assumptions,
    }


def atomic_write(path: Path, data: bytes) -> None:
    temp_path = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            temp_path = Path(temp.name)
            temp.write(data)
            temp.write(b"\n")
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def save_evidence(
    directory: Path,
    run_id: str,
    postings: list[JobPosting],
    evidence: dict[str, list[str]],
) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", run_id):
        raise OSError("Invalid run identifier.")
    folder = directory / "runs" / run_id
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write(folder / "postings.json", POSTINGS_JSON.dump_json(postings, indent=2))
    atomic_write(folder / "evidence.json", json.dumps(evidence, indent=2).encode())


def compute_stats(state: ScoutState, settings: Settings) -> dict:
    postings = state["postings"]
    stats = compute_statistics(
        postings,
        state["features_by_id"],
        state["parsed"],
        datetime.fromisoformat(state["started_at"]),
        synthetic=settings.use_fixtures or any(row.source.endswith(":fixture") for row in postings),
    )
    assumptions = [*state["assumptions"], *stats.compensation.fx_notes]
    if 0 < len(postings) < settings.min_relevant_postings:
        assumptions.append(
            f"Proceeding with {len(postings)} in-market postings, below the "
            f"{settings.min_relevant_postings}-posting minimum. "
            "Salary estimates may have low confidence."
        )
    try:
        save_evidence(settings.data_dir, state["run_id"], postings, stats.evidence)
    except OSError:
        logger.warning("Could not save posting evidence", extra={"run_id": state["run_id"]})
        assumptions.append("Posting evidence could not be saved to disk.")
    return {
        "stats": stats,
        "assumptions": assumptions,
        **(
            {
                "status": "insufficient_data",
                "error_message": "No in-market postings remained after analysis.",
                "suggestions": ["Try a more common title or a larger market."],
            }
            if not postings
            else {}
        ),
    }


def brief_stub(_: ScoutState) -> dict:
    return {}
