"""Capture a genuine approved sample and retain its source audit under DATA_DIR."""

import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from app.api.runs import TERMINAL, RunManager
from app.config import Settings
from app.errors import ScoutError
from app.models.domain import ClarifyAnswers
from app.services.render import brief_to_json, brief_to_markdown
from app.services.run_files import run_directory
from app.tools.adzuna import AdzunaClient
from app.tools.providers import ProviderRouter


def approved_settings(args: argparse.Namespace) -> Settings:
    config = Settings()
    if not args.live:
        raise ValueError("Explicit --live authorization is required.")
    if config.use_fixtures or config.use_fake_llm or config.fallback_provider != "none":
        raise ValueError(
            "Live samples require USE_FIXTURES=0, USE_FAKE_LLM=0 and FALLBACK_PROVIDER=none."
        )
    if not (0 < args.adzuna_budget <= args.confirmed_adzuna_remaining and args.llm_budget >= 7):
        raise ValueError(
            "Provide explicit approved budgets within the confirmed provider allowance."
        )
    config.require_openrouter_key()
    config.require_adzuna_credentials()
    return config.model_copy(
        update={
            "adzuna_http_budget": args.adzuna_budget,
            "llm_request_budget": args.llm_budget,
            "langsmith_tracing": False,
        }
    )


async def capture(config: Settings, text: str, output: Path) -> None:
    if output.exists():
        raise ValueError("The output path already exists. Choose a new path.")
    questions = []
    async with httpx.AsyncClient(
        transport=httpx.AsyncHTTPTransport(retries=0), trust_env=False
    ) as client:
        provider = AdzunaClient(config, client, live=True)
        manager = RunManager(config, router=ProviderRouter(provider))
        try:
            run = manager.start(text)
            while run.status not in TERMINAL:
                if run.status == "needs_input":
                    pending = run.pending
                    assert pending is not None
                    answers = {}
                    for question in pending.questions:
                        labels = ", ".join(
                            f"{option.value}: {option.label}" for option in question.options
                        )
                        answers[question.id] = await asyncio.to_thread(
                            input,
                            f"{question.title} ({labels})\n> ",
                        )
                    free_text = await asyncio.to_thread(
                        input, "Additional free-text clarification (optional): "
                    )
                    answer = ClarifyAnswers(
                        answers=answers,
                        free_text=free_text or None,
                        skipped=not any(answers.values()) and not free_text,
                    )
                    questions.append(
                        {
                            "questions": [q.model_dump(mode="json") for q in pending.questions],
                            "answers": answer.model_dump(mode="json"),
                        }
                    )
                    manager.resume(run, answer)
                else:
                    await run.changed.wait()
            if run.status != "completed" or run.brief_id is None:
                raise ValueError("The research run did not complete. No sample was exported.")
            brief = manager.store.load(run.brief_id)
            if (
                brief is None
                or brief.stats.synthetic
                or config.use_fake_llm
                or not provider.http_attempts[run.id]
            ):
                raise ValueError(
                    "Sample export requires verified live execution and non-synthetic postings."
                )
            audit = run_directory(config.data_dir, run.id)
            evidence_ids = set(brief.stats.evidence["demand.postings_n"])
            rows = json.loads((audit / "postings.json").read_text())
            if {row["id"] for row in rows} != evidence_ids or not all(
                row["source"] == "adzuna" for row in rows
            ):
                raise ValueError("Saved postings do not match the live evidence.")
            output.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=output.parent, prefix=".sample-") as temp:
                files = Path(temp) / "report"
                files.mkdir()
                artifacts = {
                    "request.txt": text,
                    "questions.json": json.dumps(questions, indent=2, ensure_ascii=False),
                    "brief.json": brief_to_json(brief),
                    "brief.md": brief_to_markdown(brief),
                    "run_log.txt": "\n".join(
                        [f"{event.seq} {event.type}" for event in run.events]
                        + [
                            f"Model attempts: {len(manager.llm.metrics(run.id))}",
                            f"Adzuna HTTP attempts: {provider.http_attempts[run.id]}",
                            f"Local audit: runs/{run.id}/postings.json and evidence.json",
                            *brief.run_notes.limitations,
                        ]
                    ),
                }
                for name, content in artifacts.items():
                    (files / name).write_text(manager.redaction.redact(content) + "\n")
                if output.exists():
                    raise ValueError(
                        "The output path appeared during execution. No files were replaced."
                    )
                files.rename(output)
            print(f"Sample saved to {output}. Source audit retained locally under {audit}.")
        finally:
            await manager.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request_text")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--llm-budget", type=int, required=True)
    parser.add_argument("--adzuna-budget", type=int, required=True)
    parser.add_argument("--confirmed-adzuna-remaining", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        config = approved_settings(args)
        asyncio.run(capture(config, args.request_text, args.output))
    except (ScoutError, ValueError, OSError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
