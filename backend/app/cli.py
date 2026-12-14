import argparse
import asyncio
import json
import sys
from time import monotonic
from uuid import uuid4

from app.agent.graph import IntakeRunner, analyse_postings
from app.config import Settings
from app.errors import ScoutError
from app.logging import SecretRedactionFilter, configure_logging
from app.models.domain import ClarifyAnswers, JobPosting, ParsedRequest, SearchQuery
from app.services.llm import LLMService
from app.services.run_files import run_directory
from app.services.run_metrics import save_run_metrics
from app.tools.adzuna import AdzunaClient
from app.tools.providers import ProviderRouter

try:
    import termios
except ImportError:  # POSIX terminal queues are unavailable on other platforms.
    termios = None


def read_answer(prompt: str) -> str:
    if termios is not None and sys.stdin.isatty():
        # Keystrokes typed during research or at the previous prompt aren't this answer.
        termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    print(prompt, end="", flush=True)
    line = sys.stdin.readline()
    if not line:
        raise EOFError
    return line.strip()


def prompt_answers(payload: dict) -> ClarifyAnswers:
    answers = {}
    for question in payload["questions"]:
        options = question["options"]
        lines = [question["title"]]
        lines.extend(f"  {index}. {option['label']}" for index, option in enumerate(options, 1))
        lines.append("Option, custom answer, or Enter to skip: ")
        value = read_answer("\n".join(lines))
        if value.isascii() and value.isdecimal() and len(value) <= 2:
            index = int(value)
            value = options[index - 1]["value"] if 1 <= index <= len(options) else ""
        answers[question["id"]] = value or None

    try:
        free_text = read_answer("Anything else? Press Enter to continue: ")
    except EOFError:
        free_text = ""
    return ClarifyAnswers(
        answers=answers,
        free_text=free_text or None,
        skipped=not any(answers.values()) and not free_text,
    )


async def analysis_fixture(settings: Settings) -> list[JobPosting]:
    provider = AdzunaClient(settings, None)
    query = SearchQuery(what="synthetic large", where="Bangalore", country="in")
    postings = []
    while True:
        page = await provider.search(query)
        postings.extend(page.postings)
        if not page.has_more:
            return postings
        query = query.model_copy(update={"page": query.page + 1})


def stats_summary(state: dict) -> dict | None:
    stats = state.get("stats")
    if stats is None:
        return None
    result = stats.model_dump(mode="json", exclude={"evidence"})
    result["audit_run_id"] = state["run_id"]
    return result


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Try the intake, fixture search, analysis and market brief."
    )
    parser.add_argument("request", nargs="?")
    parser.add_argument(
        "--analysis-fixture",
        action="store_true",
        help="Analyse all 600 synthetic rows using FakeLLM.",
    )
    parser.add_argument(
        "--fake-llm", action="store_true", help="Use deterministic offline responses."
    )
    args = parser.parse_args()
    if bool(args.request) == args.analysis_fixture:
        parser.error("Provide a request or select --analysis-fixture.")
    settings = Settings().model_copy(
        update={
            "use_fixtures": True,
            "fallback_provider": "none",
            "langsmith_tracing": False,
        }
    )
    if args.fake_llm or args.analysis_fixture:
        settings = settings.model_copy(update={"use_fake_llm": True})
    redaction = SecretRedactionFilter(settings.api_secrets())
    configure_logging(redaction)
    try:
        llm = LLMService(settings)
        run_id = str(uuid4())
        started = monotonic()
        if args.analysis_fixture:
            postings = asyncio.run(analysis_fixture(settings))
            parsed = ParsedRequest(
                role="Data Analyst",
                city="Bengaluru",
                country_code="IN",
                currency="INR",
            )
            state = analyse_postings(settings, llm, run_id, parsed, postings)
            save_run_metrics(
                settings.data_dir,
                run_id,
                llm,
                None,
                state,
                monotonic() - started,
                0,
                state["status"],
            )
            print(json.dumps(stats_summary(state), indent=2, ensure_ascii=False))
            return
        provider = AdzunaClient(settings, None, market_fixtures=True)
        runner = IntakeRunner(settings, llm, router=ProviderRouter(provider))
        state = runner.start(run_id, redaction.redact(args.request))
        wait = 0.0
        if state.get("__interrupt__"):
            paused = monotonic()
            answers = prompt_answers(state["__interrupt__"][0].value)
            wait = monotonic() - paused
            answers = answers.model_copy(
                update={
                    "answers": {
                        redaction.redact(key): redaction.redact(value) if value else value
                        for key, value in answers.answers.items()
                    },
                    "free_text": redaction.redact(answers.free_text) if answers.free_text else None,
                }
            )
            state = runner.resume(run_id, answers)
        save_run_metrics(
            settings.data_dir,
            run_id,
            llm,
            provider,
            state,
            monotonic() - started,
            wait,
            state["status"],
        )
        if state["status"] == "failed":
            parser.exit(1, f"{state['error_message']}\nModel calls: {state['llm_calls']}\n")
        brief_paths = None
        if state["status"] == "completed":
            directory = run_directory(settings.data_dir, run_id)
            brief_paths = {
                name: str(directory / f"brief.{extension}")
                for name, extension in (
                    ("json", "json"),
                    ("markdown", "md"),
                )
            }
        print(
            json.dumps(
                {
                    "parsed": state["parsed"].model_dump(mode="json"),
                    "assumptions": state["assumptions"],
                    "qa_log": state["qa_log"],
                    "reached_plan": state["reached_plan"],
                    "model_calls": state["llm_calls"],
                    "status": state["status"],
                    "data_source": "Synthetic fixtures",
                    "fetched_count": state["fetched_count"],
                    "removed_count": state["removed_count"],
                    "relevant_count": state["relevant_count"],
                    "outside_market_count": len(state["outside_market"]),
                    "broaden_log": state["broaden_log"],
                    "message": state["error_message"],
                    "suggestions": state["suggestions"],
                    "stats": stats_summary(state),
                    "brief_files": brief_paths,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    except ScoutError as error:
        parser.exit(1, error.user_message + "\n")
    except EOFError:
        parser.exit(
            1, "\nInput closed before clarification finished. Run again with stdin attached.\n"
        )


if __name__ == "__main__":
    main()
