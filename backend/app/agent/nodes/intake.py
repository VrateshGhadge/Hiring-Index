import re

from app.agent.prompts.intake import intake_messages
from app.agent.routing import check_scope, find_location, is_vague
from app.agent.state import ScoutState
from app.errors import LLMOutputError
from app.models.domain import ParsedRequest
from app.services.llm import CallBudget, LLMService

EMPTY_REQUEST_MESSAGE = "Enter a role and location to start."


def intake_parse(state: ScoutState, llm: LLMService) -> dict:
    text = state["request_text"]
    if not text.strip():
        return {"status": "failed", "error_message": EMPTY_REQUEST_MESSAGE}
    budget = CallBudget(calls=state["llm_calls"])
    try:
        parsed = llm.structured_call(
            intake_messages(text),
            ParsedRequest,
            budget=budget,
            run_id=state["run_id"],
            node="intake_parse",
        )
    except LLMOutputError as error:
        return {"status": "failed", "error_message": error.user_message, "llm_calls": budget.calls}

    # Preserve explicitly named alternates even when the model returns only one.
    role_phrase = re.split(r",|\s+in\s+", text, maxsplit=1, flags=re.IGNORECASE)[0]
    alternatives = re.split(r"\s+or\s+", role_phrase, flags=re.IGNORECASE)
    if (
        len(alternatives) > 1
        and all(len(item.split()) >= 2 and not find_location(item) for item in alternatives)
        and not is_vague(parsed.role)
    ):
        parsed = parsed.model_copy(
            update={"title_variants": [item.strip() for item in alternatives]}
        )
    return {"parsed": check_scope(parsed, text), "llm_calls": budget.calls}
