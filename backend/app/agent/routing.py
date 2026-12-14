import re
from typing import Literal

from langgraph.types import Send

from app.models.domain import Ambiguity, ParsedRequest
from app.tools.adzuna import CURRENCIES

from .state import ScoutState

UMBRELLAS = {
    "engineer",
    "developer",
    "manager",
    "analyst",
    "consultant",
    "designer",
    "specialist",
    "associate",
}
VAGUE = {"", "any", "whatever", "idk", "doesn't matter", "doesn’t matter", "unknown"}
# Exact localities and regions take priority over a model guess about the same name.
LOCATIONS: dict[str, tuple[str | None, str | None, str]] = {
    "bangalore": ("Bengaluru", "Karnataka", "IN"),
    "bengaluru": ("Bengaluru", "Karnataka", "IN"),
    "mumbai": ("Mumbai", "Maharashtra", "IN"),
    "delhi": ("Delhi", None, "IN"),
    "texas": (None, "Texas", "US"),
    "austin": ("Austin", "Texas", "US"),
    "dallas-fort worth": ("Dallas–Fort Worth", "Texas", "US"),
    "dallas–fort worth": ("Dallas–Fort Worth", "Texas", "US"),
    "houston": ("Houston", "Texas", "US"),
    "san antonio": ("San Antonio", "Texas", "US"),
    "berlin": ("Berlin", None, "DE"),
    "nyc": ("New York City", "New York", "US"),
    "new york city": ("New York City", "New York", "US"),
    "london uk": ("London", None, "GB"),
    "london ontario": ("London", "Ontario", "CA"),
    "singapore": ("Singapore", None, "SG"),
    "australia": (None, None, "AU"),
    "toronto": ("Toronto", "Ontario", "CA"),
    "sydney": ("Sydney", "New South Wales", "AU"),
    "tokyo": ("Tokyo", None, "JP"),
    "japan": (None, None, "JP"),
    "india": (None, None, "IN"),
    "united states": (None, None, "US"),
    "germany": (None, None, "DE"),
    "united kingdom": (None, None, "GB"),
    "canada": (None, None, "CA"),
    "france": (None, None, "FR"),
    "new zealand": (None, None, "NZ"),
    "south africa": (None, None, "ZA"),
}
AMBIGUOUS_PLACES = {"london", "springfield"}
ALIASES = re.compile(
    r"(?<!\w)("
    + "|".join(re.escape(name) for name in sorted(LOCATIONS, key=len, reverse=True))
    + r")(?!\w)",
    re.IGNORECASE,
)


def find_location(text: str) -> str | None:
    match = ALIASES.search(re.sub(r",\s*", " ", text))
    return match.group().lower() if match else None


def is_vague(value: str | None) -> bool:
    return not value or value.strip().casefold() in VAGUE


def check_scope(parsed: ParsedRequest, text: str) -> ParsedRequest:
    raw_location = parsed.location_text or parsed.city or parsed.region or ""
    fragments = re.split(r",|\s+in\s+", text, maxsplit=1, flags=re.IGNORECASE)
    explicit_alias = find_location(fragments[1]) if len(fragments) == 2 else None
    parsed_alias = find_location(raw_location)
    key = explicit_alias or parsed_alias
    if raw_location.casefold() in AMBIGUOUS_PLACES and not parsed.region:
        key = find_location(text)
    if not key and not raw_location:
        key = find_location(text)
    if key:
        city, region, country = LOCATIONS[key]
        if explicit_alias and explicit_alias != parsed_alias:
            raw_location = explicit_alias.title()
        parsed = parsed.model_copy(
            update={
                "location_text": raw_location or key.title(),
                "city": city,
                "region": region,
                "country_code": country,
            }
        )
    issues: dict[str, Ambiguity] = {}
    if is_vague(parsed.role) or text.strip().casefold() in {"asdf", "qwerty"}:
        issues["role"] = Ambiguity(
            field="role", reason="A recognisable job title is missing.", severity="blocking"
        )
    elif parsed.role.strip().casefold() in UMBRELLAS and not parsed.title_variants:
        issues["role"] = Ambiguity(
            field="role", reason="The job title covers several specialties.", severity="high"
        )

    country = parsed.country_code
    if country and country.lower() not in CURRENCIES:
        issues["location"] = Ambiguity(
            field="location",
            reason="Choose the nearest country covered by the jobs provider.",
            severity="blocking",
        )
    elif not raw_location and not key:
        issues["location"] = Ambiguity(
            field="location", reason="A location is missing.", severity="blocking"
        )
    elif not key and raw_location.casefold() in AMBIGUOUS_PLACES and not parsed.region:
        issues["location"] = Ambiguity(
            field="location", reason="Several places share this name.", severity="high"
        )
    elif not country:
        issues["location"] = Ambiguity(
            field="location", reason="The country could not be established.", severity="blocking"
        )
    elif not parsed.city:
        issues["location"] = Ambiguity(
            field="location", reason="The search area covers multiple cities.", severity="high"
        )

    if re.search(
        r"\bremote\b.*\b(?:on[- ]?site|in[- ]office)\b"
        r"|\b(?:on[- ]?site|in[- ]office)\b.*\bremote\b",
        text,
        re.IGNORECASE,
    ) and not re.search(r"\bor\b", text, re.IGNORECASE):
        issues["work_mode"] = Ambiguity(
            field="work_mode",
            reason="The request includes conflicting work modes.",
            severity="blocking",
        )
    if (
        re.search(r"\b(entry|junior)\b", text, re.IGNORECASE)
        and re.search(r"\b(senior|lead)\b", text, re.IGNORECASE)
        and not re.search(r"\bor\b", text, re.IGNORECASE)
    ):
        issues["seniority"] = Ambiguity(
            field="seniority",
            reason="The request includes conflicting experience levels.",
            severity="blocking",
        )

    # Location-derived currency fills only an unspecified preference.
    currency = parsed.currency or (CURRENCIES.get(country.lower()) if country else None)
    return parsed.model_copy(update={"ambiguities": list(issues.values()), "currency": currency})


def route_after_intake(state: ScoutState) -> Literal["clarify", "plan", "failed"]:
    if state["status"] == "failed":
        return "failed"
    issues = state["parsed"].ambiguities
    if (
        any(item.severity == "blocking" for item in issues)
        or sum(item.severity == "high" for item in issues) >= 2
    ):
        return "clarify"
    return "plan"


def route_enough(
    state: ScoutState, minimum: int, max_retries: int, max_fetched: int
) -> Literal["analyse", "broaden", "insufficient_data", "failed"]:
    if state["status"] == "failed":
        return "failed"
    if state["relevant_count"] >= minimum:
        return "analyse"
    if state.get("provider_budget_exhausted"):
        return "analyse" if state["relevant_count"] else "insufficient_data"
    if state["retry_count"] < min(2, max_retries) and state["fetched_count"] < max_fetched:
        return "broaden"
    return "analyse" if state["relevant_count"] else "insufficient_data"


def dispatch_batches(state: ScoutState) -> list[Send] | Literal["merge_features"]:
    batches = state["analysis_batches"]
    return [Send("analyse_batch", batch) for batch in batches] if batches else "merge_features"


def route_report(state: ScoutState) -> Literal["write", "stop"]:
    return "write" if state["status"] == "running" and state["postings"] else "stop"


def route_finalise(state: ScoutState) -> Literal["finalise", "stop"]:
    return "finalise" if state["status"] == "running" and state["brief"] else "stop"
