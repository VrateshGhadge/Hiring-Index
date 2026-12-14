from typing import Any

from langgraph.types import interrupt

from app.agent.prompts.clarification import QuestionSet, clarification_messages
from app.agent.prompts.intake import intake_messages
from app.agent.routing import CURRENCIES, UMBRELLAS, check_scope, is_vague
from app.agent.state import QAEntry, ScoutState
from app.errors import LLMOutputError
from app.models.domain import ClarifyAnswers, ClarifyOption, ClarifyQuestion, ParsedRequest
from app.services.llm import CallBudget, LLMService

DISCIPLINES = [
    "Software Engineer",
    "Data Engineer",
    "Civil Engineer",
    "Mechanical Engineer",
    "Electrical Engineer",
]
ROLE_OPTIONS = {
    "analyst": ["Data Analyst", "Business Analyst", "Financial Analyst"],
    "developer": ["Backend Developer", "Frontend Developer", "Full-stack Developer"],
    "manager": ["Product Manager", "Engineering Manager", "Operations Manager"],
    "designer": ["Product Designer", "Graphic Designer", "UX Designer"],
    "consultant": ["Management Consultant", "Technical Consultant", "HR Consultant"],
    "specialist": ["IT Specialist", "HR Specialist", "Operations Specialist"],
    "associate": ["Sales Associate", "Research Associate", "Operations Associate"],
}
COUNTRIES = ["United States", "India", "United Kingdom", "Germany"]
TEXAS = ["Austin", "Dallas–Fort Worth", "Houston", "San Antonio", "Anywhere in Texas"]
FIELD_ALIASES = {
    "location_text": "location",
    "city": "location",
    "country_code": "location",
    "region": "location",
}


def default_questions(parsed: ParsedRequest) -> list[ClarifyQuestion]:
    questions = []
    for ambiguity in sorted(parsed.ambiguities, key=lambda issue: issue.severity != "blocking"):
        field = ambiguity.field
        if field == "role":
            label = "Which role or specialty should I research?"
            values = ROLE_OPTIONS.get((parsed.role or "").lower(), DISCIPLINES)
        elif field == "location":
            label = "Where should I look for postings?"
            place = (parsed.location_text or "").casefold()
            if parsed.country_code and parsed.country_code.lower() not in CURRENCIES:
                label = "What is the nearest supported market you want to search?"
                values = (
                    ["Singapore", "India", "Australia"]
                    if parsed.country_code == "JP"
                    else COUNTRIES
                )
            elif parsed.region == "Texas":
                values = TEXAS
            elif place == "london":
                values = ["London UK", "London Ontario", "Another location"]
            elif place == "springfield":
                values = [
                    "Springfield, Illinois",
                    "Springfield, Massachusetts",
                    "Springfield, Missouri",
                ]
            elif parsed.country_code == "IN":
                values = ["Bengaluru", "Mumbai", "Delhi", "India"]
            else:
                values = COUNTRIES
        elif field == "seniority":
            label, values = "Which level should I use?", ["entry", "mid", "senior", "lead"]
        else:
            label, values = "Which work arrangement should I use?", ["onsite", "hybrid", "remote"]
        questions.append(
            ClarifyQuestion(
                id=field,
                field=field,
                title=label,
                options=[ClarifyOption(value=value, label=value) for value in values],
            )
        )
    return questions[:3]


def generate_questions(state: ScoutState, llm: LLMService, limit: int) -> dict:
    parsed = state["parsed"]
    defaults = default_questions(parsed)[:limit]
    helpful = {}
    budget = CallBudget(calls=state["llm_calls"])
    try:
        output = llm.structured_call(
            clarification_messages(parsed, limit),
            QuestionSet,
            budget=budget,
            run_id=state["run_id"],
            node="generate_questions",
        )
        for question in output.questions:
            field = FIELD_ALIASES.get(question.field, question.field)
            values = {option.value.strip().casefold() for option in question.options}
            labels = {option.label.strip().casefold() for option in question.options}
            if not question.title.strip() or not 3 <= len(question.options) <= 6:
                continue
            if (
                len(values) != len(question.options)
                or len(labels) != len(values)
                or "" in values | labels
            ):
                continue
            helpful[field] = question.model_copy(
                update={"id": field, "field": field, "allow_free_text": True}
            )
    except LLMOutputError:
        # The caller can still answer deterministic questions when model availability drops.
        pass
    return {
        "questions": [helpful.get(question.field, question) for question in defaults],
        "status": "needs_input",
        "llm_calls": budget.calls,
    }


def ask_user(state: ScoutState) -> dict:
    return {
        "answers": ClarifyAnswers.model_validate(
            interrupt(
                {
                    "type": "clarify",
                    "questions": [
                        question.model_dump(mode="json") for question in state["questions"]
                    ],
                    "parsed": state["parsed"].model_dump(mode="json"),
                    "original_text": state["request_text"],
                }
            )
        )
    }


def _location_patch(
    value: str, parsed: ParsedRequest, country: str | None = None
) -> dict[str, Any]:
    inherited_currency = CURRENCIES.get((parsed.country_code or "").lower())
    return {
        "location_text": value,
        "city": None,
        "region": None,
        "country_code": country,
        "currency": None if parsed.currency == inherited_currency else parsed.currency,
    }


def selected_value(question: ClarifyQuestion, answer: str | None) -> str | None:
    if answer is None:
        return None
    for option in question.options:
        if answer.strip().casefold() in {
            option.value.strip().casefold(),
            option.label.strip().casefold(),
        }:
            if question.field in {"role", "location"}:
                return option.label.strip()
            return option.value.strip()
    return answer


def apply_answers(state: ScoutState, llm: LLMService) -> dict:
    answers = state["answers"] or ClarifyAnswers(skipped=True)
    parsed = state["parsed"]
    questions = state["questions"]
    assumptions = list(state["assumptions"])
    budget = CallBudget(calls=state["llm_calls"])
    chosen = {
        question.field: selected_value(question, answers.answers.get(question.id))
        for question in questions
        if not answers.skipped and not is_vague(answers.answers.get(question.id))
    }
    keys = {"role", "location", "seniority", "work_mode"}
    fields: dict[str, Any] = {field: value for field, value in chosen.items() if field in keys}
    user_location: ParsedRequest | None = None
    if not answers.skipped and not is_vague(answers.free_text):
        try:
            typed = llm.structured_call(
                intake_messages(answers.free_text or "", partial=True),
                ParsedRequest,
                budget=budget,
                run_id=state["run_id"],
                node="apply_answers",
            )
            override = {
                key: getattr(typed, key)
                for key in keys - {"location"}
                if not is_vague(getattr(typed, key))
            }
            if typed.location_text or typed.city or typed.region:
                override["location"] = typed.location_text or typed.city or typed.region
                user_location = typed
            for field, value in override.items():
                if field in fields and str(fields[field]).casefold() != str(value).casefold():
                    label = field.replace("_", " ")
                    assumptions.append(f"Used the written {label} answer over the selected option.")
            fields.update(override)
            if typed.currency:
                fields["currency"] = typed.currency
        except LLMOutputError:
            assumptions.append(
                "Could not interpret the written answer. Used selections and defaults."
            )

    log: list[QAEntry] = []
    for question in questions:
        value = fields.get(question.field)
        log.append(
            {"question": question.title, "answer": str(value) if not is_vague(value) else None}
        )
        if not is_vague(value):
            continue
        if question.field == "role":
            role = (parsed.role or "").casefold()
            value = (
                ROLE_OPTIONS.get(role, DISCIPLINES)[0]
                if role in UMBRELLAS or is_vague(role)
                else "Software Engineer"
            )
        elif question.field == "location":
            if parsed.country_code == "JP":
                value = "Singapore"
            elif parsed.region == "Texas":
                value = "Anywhere in Texas"
            elif parsed.country_code == "IN":
                value = "India"
            else:
                value = question.options[0].value
        else:
            value = "any"
        fields[question.field] = value
        assumptions.append(f"Assumed {value} for {question.field.replace('_', ' ')}.")

    location = fields.pop("location", None)
    if location:
        update = _location_patch(
            location, parsed, user_location.country_code if user_location else None
        )
        if user_location:
            update.update(city=user_location.city, region=user_location.region)
        elif parsed.country_code and parsed.country_code.lower() in CURRENCIES:
            update.update(country_code=parsed.country_code, region=parsed.region, city=location)
        fields = {**update, **fields}
    if "role" in fields and fields["role"] != parsed.role:
        fields["title_variants"] = []

    # Only accept the documented choice values for optional enum fields.
    for field, values in (
        ("seniority", {"entry", "mid", "senior", "lead", "any"}),
        ("work_mode", {"onsite", "hybrid", "remote", "any"}),
    ):
        if field in fields:
            fields[field] = str(fields[field]).lower()
            if fields[field] not in values:
                fields[field] = "any"
                assumptions.append(
                    f"Assumed any {field.replace('_', ' ')} because the answer was unclear."
                )
    updated = check_scope(ParsedRequest.model_validate({**parsed.model_dump(), **fields}), "")
    assumptions.extend(
        issue.reason for issue in updated.ambiguities if issue.reason not in assumptions
    )
    return {
        "parsed": updated,
        "qa_log": [*state["qa_log"], *log],
        "assumptions": assumptions,
        "clarify_rounds": state["clarify_rounds"] + 1,
        "llm_calls": budget.calls,
        "status": "running",
    }
