import asyncio
import json
import logging
import re
from collections import defaultdict

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.config import get_stream_writer
from pydantic import ValidationError

from app.agent.prompts.search import FETCH_V1, plan_messages
from app.agent.routing import CURRENCIES, LOCATIONS, find_location
from app.agent.state import ScoutState
from app.config import Settings
from app.errors import (
    LLMOutputError,
    ProviderBudgetExhausted,
    ProviderError,
    ProviderRateLimited,
    ScoutError,
)
from app.models.domain import JobPosting, SearchPlan, SearchQuery
from app.services.dedupe import dedupe_postings
from app.services.llm import CallBudget, LLMService
from app.tools.providers import ProviderRouter, provider_run_id
from app.tools.search import SearchJobsInput, make_search_jobs

logger = logging.getLogger(__name__)
SYNONYMS = {
    "backend engineer": ["Backend Developer", "Backend Software Engineer", "Server Side Engineer"],
    "software engineer": ["Software Developer", "Software Development Engineer"],
    "data analyst": ["Data Analytics Analyst", "Data Reporting Analyst"],
}
COMMON = {
    "senior",
    "junior",
    "lead",
    "staff",
    "principal",
    "mid",
    "entry",
    "level",
    "sr",
    "jr",
    "and",
}
GENERIC_ROLES = {"engineer", "developer", "scientist", "analyst", "manager", "specialist"}
DISTINCT = {
    "sales",
    "marketing",
    "civil",
    "mechanical",
    "electrical",
    "chemical",
    "frontend",
    "recruiter",
    "hardware",
    "aerospace",
    "devops",
    "qa",
}


def words(text: str) -> set[str]:
    return set(re.findall(r"[\w+#]+", text.casefold())) - COMMON


def related(variant: str, canonical: str) -> bool:
    candidate, reference = words(variant), words(canonical)
    return bool(candidate & reference) and not ((candidate & DISTINCT) - reference)


def clearly_off_target(title: str, variants: list[str]) -> bool:
    tokens = words(title)
    recognisable = DISTINCT | (GENERIC_ROLES - {"specialist"}) | {"nurse"}
    return bool(
        variants
        and len(tokens) >= 2
        and tokens & recognisable
        and all(not related(title, variant) for variant in variants)
    )


def allowed_variant(variant: str, role: str, seniority: str) -> bool:
    candidate, reference = words(variant), words(role)
    if variant.casefold() in {title.casefold() for title in SYNONYMS.get(role.casefold(), [])}:
        return True
    specificity = reference - GENERIC_ROLES
    level = set(re.findall(r"\w+", variant.casefold())) & (COMMON - {"and"})
    requested_level = set(re.findall(r"\w+", role.casefold())) | {seniority}
    return (
        related(variant, role)
        and (not specificity or bool(candidate & specificity))
        and not (level - requested_level)
    )


def make_queries(titles: list[str], location: str, country: str, days: int) -> list[SearchQuery]:
    return [
        SearchQuery(what=title, where=location, country=country.lower(), max_days_old=days)
        for title in titles
    ]


def plan_search(state: ScoutState, llm: LLMService, settings: Settings) -> dict:
    request = state["parsed"]
    role = request.role
    country = request.country_code
    location = request.city or request.region or request.location_text
    if not role or not country or country.lower() not in CURRENCIES or not location:
        return {
            "status": "failed",
            "error_message": "Provide a role and a supported search location.",
        }
    # Preserve alternate titles explicitly entered by the user, even across disciplines.
    role_phrase = re.split(r",|\s+in\s+", state["request_text"], maxsplit=1, flags=re.IGNORECASE)[0]
    explicit_titles = {
        " ".join(title.split()).casefold()
        for title in re.split(r"\s+or\s+", role_phrase, flags=re.IGNORECASE)
    }
    titles = [role]
    seen = {role.casefold()}
    for title in request.title_variants:
        title = " ".join(title.split())
        if (
            len(titles) < 4
            and (
                title.casefold() in explicit_titles
                or allowed_variant(title, role, request.seniority)
            )
            and title.casefold() not in seen
        ):
            titles.append(title)
            seen.add(title.casefold())
    rationale = "Search the requested role and close title variants in the selected market."
    budget = CallBudget(calls=state["llm_calls"])
    try:
        proposed = llm.structured_call(
            plan_messages(request),
            SearchPlan,
            budget=budget,
            run_id=state["run_id"],
            node="plan_search",
        )
        for title in proposed.title_variants:
            title = " ".join(title.split())
            if (
                len(titles) < 4
                and allowed_variant(title, role, request.seniority)
                and title.casefold() not in seen
            ):
                titles.append(title)
                seen.add(title.casefold())
        rationale = proposed.rationale.split(". ", 1)[0].strip()[:240] or rationale
    except LLMOutputError:
        pass
    if len(titles) == 1:
        titles += SYNONYMS.get(role.casefold(), [])[:1]
    if len(titles) == 1 and request.seniority != "any":
        variant = f"{request.seniority.title()} {role}"
        if not role.casefold().startswith(request.seniority + " "):
            titles.append(variant)

    days = 30
    plan = SearchPlan(
        title_variants=titles,
        location=location,
        country_code=country,
        max_days_old=days,
        target_postings=settings.target_postings,
        queries=make_queries(titles, location, country, days),
        rationale=rationale,
    )
    get_stream_writer()({"type": "feed", "t": "now", "text": rationale})
    return {"plan": plan, "reached_plan": True, "llm_calls": budget.calls}


def query_key(query: SearchQuery) -> tuple:
    return (
        query.what.casefold(),
        (query.where or "").casefold(),
        query.country or "",
        query.max_days_old,
        query.page,
    )


def fit_page(query: SearchQuery, available: int) -> SearchQuery:
    if query.results_per_page <= available:
        return query
    # When a smaller final request is necessary, preserve the provider's row offset.
    offset = (query.page - 1) * query.results_per_page
    size = next(size for size in range(available, 0, -1) if offset % size == 0)
    return query.model_copy(update={"page": offset // size + 1, "results_per_page": size})


async def _fetch_round(
    state: ScoutState,
    llm: LLMService,
    settings: Settings,
    router: ProviderRouter,
    write,
    *,
    stream_counts: bool = False,
) -> dict:
    plan = state["plan"]
    if plan is None:
        raise ValueError("A search plan is required before fetching.")
    tool = make_search_jobs(router, raise_provider_errors=True)
    ready = {query_key(q): q for q in plan.queries}
    ledger = list(state["fetched_queries"])
    for query in ledger:
        ready.pop(query_key(query), None)
    budget = CallBudget(calls=state["llm_calls"])
    messages = [SystemMessage(FETCH_V1), HumanMessage(plan.model_dump_json())]
    postings: list[JobPosting] = []
    scopes = {key: list(levels) for key, levels in state["posting_scopes"].items()}
    errors: list[ScoutError] = []
    successes = state["successful_pages"]
    calls = 0
    fallback = False
    remaining = min(
        settings.max_postings_fetch - len(state["raw_postings"]),
        plan.target_postings - state["relevant_count"],
    )
    while ready and calls < settings.max_fetch_tool_calls and len(postings) < remaining:
        candidates = []
        if not fallback:
            try:
                allowed = json.dumps([item.model_dump() for item in ready.values()])
                reply = await asyncio.to_thread(
                    llm.choose_search_tools,
                    [*messages, HumanMessage(f"Currently available queries: {allowed}")],
                    tool,
                    budget,
                    run_id=state["run_id"],
                )
                if reply.tool_calls and not reply.invalid_tool_calls:
                    for call in reply.tool_calls:
                        if call["name"] != tool.name or not call.get("id"):
                            raise ValueError("Malformed or unsupported search tool call.")
                        query = SearchJobsInput.model_validate(call["args"])
                        key = query_key(query)
                        if key not in ready or any(
                            key == query_key(item[1]) for item in candidates
                        ):
                            raise ValueError("Query is repeated or outside the approved plan.")
                        candidates.append((call["id"], ready[key]))
                    if len({call_id for call_id, _ in candidates}) != len(candidates):
                        raise ValueError("Repeated tool call identifier.")
                else:
                    fallback = True
            except (LLMOutputError, ValidationError, ValueError):
                fallback = True
        if fallback:
            # Complete an open page sequence before spending calls on another variant.
            query = max(ready.values(), key=lambda item: item.page)
            candidates = [(f"fallback-{calls + 1}", query)]
        else:
            messages.append(reply)
        for call_id, query in candidates:
            if calls >= settings.max_fetch_tool_calls or len(postings) >= remaining:
                break
            ready.pop(query_key(query))
            query = fit_page(query, remaining - len(postings))
            ledger.append(query)
            calls += 1
            path = "deterministic fallback" if fallback else "model-driven"
            logger.info(
                "Executing %s search call %d",
                path,
                calls,
                extra={"run_id": state["run_id"], "node": "fetch_postings"},
            )
            try:
                result = await tool.ainvoke(
                    {
                        "type": "tool_call",
                        "name": tool.name,
                        "id": call_id,
                        "args": query.model_dump(),
                    }
                )
            except ScoutError as error:
                errors.append(error)
                content = error.user_message
                total = len(state["raw_postings"]) + len(postings)
                message = f"Search call {calls}, page {query.page} failed. {total} fetched so far."
            else:
                content = result.content
                summary = json.loads(content)
                successes += 1
                accepted = (result.artifact or [])[: remaining - len(postings)]
                postings.extend(accepted)
                for posting in accepted:
                    levels = scopes.setdefault(f"{posting.source}:{posting.id}", [])
                    if state["retry_count"] not in levels:
                        levels.append(state["retry_count"])
                if summary["has_more"]:
                    # Carry forward the actual page size and offset used.
                    next_page = query.model_copy(update={"page": query.page + 1})
                    ready[query_key(next_page)] = next_page
                total = len(state["raw_postings"]) + len(postings)
                fixture = " fixture" if settings.use_fixtures else ""
                returned = summary["returned"]
                kept = f" Kept {len(accepted)} within the cap." if returned != len(accepted) else ""
                message = (
                    f"Search call {calls}, page {query.page} returned "
                    f"{returned}{fixture} postings.{kept} {total} fetched so far."
                )
            write({"type": "feed", "t": "now", "text": message})
            if stream_counts:
                write({"type": "fetch.count", "postings": total})
            if not fallback:
                messages.append(ToolMessage(content=content, tool_call_id=call_id))
            if errors and isinstance(errors[-1], ProviderBudgetExhausted):
                ready.clear()
                break
    assumptions = list(state["assumptions"])
    quota_exhausted = any(isinstance(error, ProviderBudgetExhausted) for error in errors)
    if quota_exhausted:
        note = (
            "The approved Adzuna HTTP budget was exhausted. Analysis uses the available postings."
        )
        if note not in assumptions:
            assumptions.append(note)
    failure = {}
    if errors and successes == 0:
        error_type = (
            ProviderRateLimited
            if all(isinstance(error, ProviderRateLimited) for error in errors)
            else ProviderError
        )
        failure = fetch_failure(
            error_type(user_message="Job searches failed. Try again in a minute.")
        )
    return {
        "raw_postings": postings,
        "assumptions": assumptions,
        "fetched_queries": ledger,
        "posting_scopes": scopes,
        "fetch_errors": [error.user_message for error in errors],
        "successful_pages": successes,
        "provider_budget_exhausted": quota_exhausted,
        "llm_calls": budget.calls,
        **failure,
    }


def fetch_failure(error: ScoutError) -> dict:
    return {
        "status": "failed",
        "error_message": error.user_message,
        "failure_code": error.code,
        "recoverable": error.recoverable,
    }


def fetch_postings(
    state: ScoutState, llm: LLMService, settings: Settings, router: ProviderRouter
) -> dict:
    token = provider_run_id.set(state["run_id"])
    try:
        return asyncio.run(_fetch_round(state, llm, settings, router, get_stream_writer()))
    finally:
        provider_run_id.reset(token)


async def fetch_postings_async(
    state: ScoutState, llm: LLMService, settings: Settings, router: ProviderRouter
) -> dict:
    token = provider_run_id.set(state["run_id"])
    try:
        return await _fetch_round(
            state, llm, settings, router, get_stream_writer(), stream_counts=True
        )
    finally:
        provider_run_id.reset(token)


def dedupe_filter(state: ScoutState) -> dict:
    plan = state["plan"]
    assert plan is not None
    unique, _, reasons = dedupe_postings(state["raw_postings"])
    request = state["parsed"]
    requested_area = request.city or request.region
    scope_alias = find_location(requested_area or "")
    in_market, neighbors = [], []
    excluded: dict[str, int] = defaultdict(int)
    for posting in unique:
        if posting.country_code and posting.country_code != plan.country_code:
            excluded["outside_country"] += 1
            continue
        if clearly_off_target(posting.title, plan.title_variants):
            excluded["off_target_title"] += 1
            continue
        location = " ".join([posting.location_text or "", *posting.area]).casefold()
        alias = find_location(location)
        known_area = LOCATIONS.get(alias or "")
        original_area = LOCATIONS.get(scope_alias or "")
        explicitly_outside = bool(
            requested_area
            and location.strip()
            and requested_area.casefold() not in location
            and (
                not original_area
                or not known_area
                or (
                    original_area[0] != known_area[0]
                    if request.city
                    else original_area[1] != known_area[1]
                )
            )
        )
        if explicitly_outside:
            neighbors.append(posting)
        else:
            in_market.append(posting)
    count = len(state["raw_postings"])
    return {
        "postings": in_market,
        "outside_market": neighbors,
        "dedupe_report": {**reasons, **excluded, "outside_market": len(neighbors)},
        "fetched_count": count,
        "removed_count": count - len(in_market) - len(neighbors),
        "relevant_count": len(in_market),
    }


def broaden_search(state: ScoutState) -> dict:
    plan = state["plan"]
    assert plan is not None
    level = state["retry_count"] + 1
    request = state["parsed"]
    titles = list(plan.title_variants)
    location, days = plan.location, plan.max_days_old
    additions = []
    widened = None
    changes = []
    if level == 1:
        additions = [
            title
            for title in SYNONYMS.get((request.role or "").casefold(), [])
            if title.casefold() not in {item.casefold() for item in titles}
        ][:3]
        titles.extend(additions)
        days = min(90, days * 2)
        changes = [*additions, f"Last {days} days"]
    elif request.city:
        location = request.region if request.region != plan.location else ""
        location = location or ""
    else:
        location = ""
    if level == 2 and location != plan.location:
        widened = location or f"Country-wide ({plan.country_code})"
        changes = [widened]
    if level == 2 and widened is None:
        # An already country-wide search can only widen the time window.
        days = min(90, days * 2)
        changes = [f"Last {days} days"]
    reason = f"Only {state['relevant_count']} in-market postings after filtering."
    get_stream_writer()(
        {"type": "broadening", "attempt": level + 1, "of": 3, "reason": reason, "added": changes}
    )
    entry = {
        "attempt": level + 1,
        "reason": reason,
        "added_titles": additions,
        "widened_location": widened,
        "new_max_days_old": days,
    }
    return {
        "plan": plan.model_copy(
            update={
                "title_variants": titles,
                "location": location,
                "max_days_old": days,
                "queries": make_queries(titles, location, plan.country_code, days),
                "broaden_level": level,
            }
        ),
        "retry_count": level,
        "broaden_log": [*state["broaden_log"], entry],
    }


def insufficient_data(_: ScoutState) -> dict:
    return {
        "status": "insufficient_data",
        "error_message": "No relevant postings were found in the requested market.",
        "suggestions": [
            "Try a more common title.",
            "Choose a larger market within the same country.",
        ],
    }
