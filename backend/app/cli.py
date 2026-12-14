import argparse
import json
import sys
from uuid import uuid4

from app.agent.graph import IntakeRunner
from app.config import Settings
from app.errors import ScoutError
from app.logging import SecretRedactionFilter, configure_logging
from app.models.domain import ClarifyAnswers
from app.services.llm import LLMService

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


def main() -> None:
    parser = argparse.ArgumentParser(description="Try the intake and fixture search graph.")
    parser.add_argument("request")
    parser.add_argument(
        "--fake-llm", action="store_true", help="Use deterministic offline responses."
    )
    args = parser.parse_args()
    settings = Settings().model_copy(
        update={
            "use_fixtures": True,
            "fallback_provider": "none",
            "langsmith_tracing": False,
        }
    )
    if args.fake_llm:
        settings = settings.model_copy(update={"use_fake_llm": True})
    configure_logging(SecretRedactionFilter(settings.api_secrets()))
    try:
        runner = IntakeRunner(settings, LLMService(settings))
        run_id = str(uuid4())
        state = runner.start(run_id, args.request)
        if state.get("__interrupt__"):
            state = runner.resume(run_id, prompt_answers(state["__interrupt__"][0].value))
        if state["status"] == "failed":
            parser.exit(1, f"{state['error_message']}\nModel calls: {state['llm_calls']}\n")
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
