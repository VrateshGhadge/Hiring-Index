import json
import re

from langchain_core.messages import BaseMessage
from pydantic import BaseModel

from app.agent.prompts.analysis import BatchExtraction, PostingInput
from app.agent.prompts.brief import BriefNarrative, pick_narrative
from app.agent.prompts.clarification import QuestionSet
from app.agent.routing import AMBIGUOUS_PLACES, find_location
from app.models.domain import ParsedRequest, PostingFeatures, SearchPlan, SearchQuery


def fixture_response(messages: list[BaseMessage], schema: type[BaseModel]) -> BaseModel:
    if schema is BriefNarrative:
        body = messages[1].text.split("<brief_options>\n", 1)[1].split("\n</brief_options>", 1)[0]
        return pick_narrative(json.loads(body))
    if schema is BatchExtraction:
        from app.agent.nodes.analysis import mode_in, title_seniority
        from app.services.skills import known_skills

        body = messages[1].text.split("<postings>\n", 1)[1].split("\n</postings>", 1)[0]
        rows = [
            PostingInput.model_validate(dict(zip(PostingInput.model_fields, item, strict=True)))
            for item in json.loads(body)
        ]
        return BatchExtraction(
            features=[
                PostingFeatures(
                    posting_id=row.id,
                    is_relevant=True,
                    relevance_reason="Matches fixture search scope.",
                    seniority=title_seniority(row.title),
                    work_mode=mode_in(row.title + " " + row.description),
                    skills=sorted(known_skills(row.title + " " + row.description)),
                )
                for row in rows
            ]
        )
    if schema is QuestionSet:
        from app.agent.nodes.clarify import default_questions

        text = messages[1].text
        parsed = ParsedRequest.model_validate_json(
            text.split("<request_data>\n")[1].split("\n</request_data>")[0]
        )
        return QuestionSet(questions=default_questions(parsed))
    if schema is SearchPlan:
        parsed = ParsedRequest.model_validate_json(messages[1].text)
        role = parsed.role or ""
        location = parsed.city or parsed.region or parsed.location_text or ""
        country = parsed.country_code or "IN"
        return SearchPlan(
            title_variants=[role],
            location=location,
            country_code=country,
            max_days_old=30,
            target_postings=300,
            queries=[SearchQuery(what=role, where=location, country=country.lower())],
            rationale="Search the requested title in the selected market.",
        )
    if schema is not ParsedRequest:
        raise ValueError("Provide a canned response for this schema in FakeLLM.")
    message = messages[1].text
    return parse_fixture_request(message)


SENIORITY_HINTS = {
    "junior": "entry",
    "entry": "entry",
    "entry-level": "entry",
    "mid": "mid",
    "mid-level": "mid",
    "senior": "senior",
    "lead": "lead",
}
CURRENCY_PATTERN = "USD|INR|EUR|GBP|CAD|AUD|CHF|PLN|SGD|NZD|BRL|MXN|ZAR"


def parse_fixture_request(message: str) -> ParsedRequest:
    text = message.split("<user_data>\n", 1)[-1].rsplit("\n</user_data>", 1)[0].strip()
    text = " ".join(text.split())
    text = re.sub(r"\bbanglore\b", "Bangalore", text, flags=re.IGNORECASE)
    partial = message.startswith("Clarification answer only")
    text = re.sub(
        r"^(?:(?:i|we)\s+(?:want|need)\s+(?:to\s+)+hire|(?:please\s+)?hire)\s+(?:(?:a|an)\s+)?",
        "",
        text,
        flags=re.IGNORECASE,
    )
    parts = re.split(r",\s*|\s+in\s+", text, flags=re.IGNORECASE)
    title = parts[0].strip()
    location = find_location(text)
    if (
        title.casefold() in {"asdf", "qwerty"}
        or not any(c.isalpha() for c in title)
        or (location and title.casefold() == location)
    ):
        title = ""
    hint = "|".join(sorted(SENIORITY_HINTS, key=len, reverse=True))
    level = re.search(rf"\b({hint})\b", text, re.IGNORECASE)
    if partial and re.fullmatch(
        rf"(?:{hint})(?: role)?|remote|hybrid|onsite|{CURRENCY_PATTERN}", title, re.IGNORECASE
    ):
        title = ""
    title = re.sub(rf"^(?:{hint})\s+", "", title, flags=re.IGNORECASE)
    alternates = re.split(r"\s+or\s+", title, flags=re.IGNORECASE)
    role = alternates[0]
    if role.casefold() == "backend":
        role = "Backend Engineer"
    elif role.islower() or role.isupper():
        role = role.title()
    fields = {"role": role or None, "title_variants": alternates if len(alternates) > 1 else []}
    if location or len(parts) > 1 and parts[1].casefold() in AMBIGUOUS_PLACES:
        fields["location_text"] = (location or parts[1]).title()
    elif len(parts) > 1 and not partial:
        fields["location_text"] = parts[1]
    if level:
        fields["seniority"] = SENIORITY_HINTS[level[1].casefold()]
    for work_mode in ("remote", "hybrid", "onsite"):
        if re.search(rf"\b{work_mode}\b", text, re.IGNORECASE):
            fields["work_mode"] = work_mode
            break
    currency = re.search(rf"\b(?:{CURRENCY_PATTERN})\b", text, re.IGNORECASE)
    if currency:
        fields["currency"] = currency[0].upper()
    return ParsedRequest.model_validate(fields)
