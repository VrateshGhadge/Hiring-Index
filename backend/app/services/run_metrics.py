import json
import logging
from collections import Counter
from pathlib import Path

from app.services.llm import LLMService
from app.services.run_files import atomic_write, run_directory

logger = logging.getLogger(__name__)


def save_run_metrics(
    directory: Path,
    run_id: str,
    llm: LLMService,
    provider,
    state: dict,
    elapsed: float,
    clarification: float,
    status: str,
) -> None:
    attempts = llm.metrics(run_id)
    batches = state.get("batch_notes", [])
    payload = {
        "status": status,
        "simulated_llm": llm.fake is not None,
        "llm_attempts": len(attempts),
        "successful": sum(row["status"] == "succeeded" for row in attempts),
        "failed": sum(row["status"] == "failed" for row in attempts),
        "retries": sum(row["retry"] and not row["fallback"] for row in attempts),
        "fallback_calls": sum(row["fallback"] for row in attempts),
        "by_model": dict(Counter(row["model"] for row in attempts)),
        "by_node": dict(Counter(row["node"] for row in attempts)),
        "input_tokens_estimate": sum(row["input_tokens_estimate"] for row in attempts),
        "output_tokens_estimate": sum(row["output_tokens_estimate"] for row in attempts),
        "attempts": attempts,
        "adzuna_http_attempts": getattr(provider, "http_attempts", {}).get(run_id, 0),
        "provider_cache_hits": getattr(provider, "cache_hits", {}).get(run_id, 0),
        "analysis_batches": len(batches),
        "deterministic_fallback_batches": sum(
            bool(row["fallback"] or row["missing_ids"]) for row in batches
        ),
        "postings_fetched": max(state.get("fetched_count", 0), len(state.get("raw_postings", []))),
        "postings_analysed": len(state.get("features_by_id", {})),
        "wall_elapsed_s": round(elapsed, 3),
        "clarification_wait_s": round(clarification, 3),
        "processing_elapsed_s": round(max(0, elapsed - clarification), 3),
    }
    try:
        folder = run_directory(directory, run_id)
        folder.mkdir(parents=True, exist_ok=True)
        atomic_write(folder / "metrics.json", json.dumps(payload, indent=2).encode())
    except OSError:
        logger.warning("Could not save run metrics", extra={"run_id": run_id})
