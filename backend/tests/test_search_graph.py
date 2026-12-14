from copy import deepcopy

import pytest
from langchain_core.messages import AIMessage

from app.agent.graph import IntakeRunner
from app.agent.nodes import search
from app.agent.nodes.clarify import default_questions
from app.agent.prompts.clarification import QuestionSet
from app.agent.routing import check_scope, route_enough
from app.config import Settings
from app.errors import ProviderError, ProviderRateLimited, ProviderTimeout
from app.models.domain import ClarifyAnswers, JobPosting, ParsedRequest, SearchPlan, SearchQuery
from app.services.llm import FakeLLM, LLMService
from app.tools.providers import ProviderPage, ProviderRouter


class FixtureMarket:
    def __init__(self, resolver):
        self.resolver = resolver
        self.calls = []

    async def search(self, query):
        self.calls.append(query)
        rows = self.resolver(query)
        start = (query.page - 1) * query.results_per_page
        end = start + query.results_per_page
        return ProviderPage(rows[start:end], len(rows), query.page, end < len(rows), ["Fixtures"])


def jobs(count, *, title="Backend Engineer", city="Bangalore", country="IN", offset=0):
    return [
        JobPosting(
            id=str(index),
            source="test:fixture",
            title=title,
            location_text=city,
            country_code=country,
        )
        for index in range(offset, count + offset)
    ]


def runner(provider, *, tools=(), responses=(), **kwargs):
    settings = Settings(
        _env_file=None,
        use_fixtures=True,
        fallback_provider="none",
        use_fake_llm=True,
        **kwargs,
    )
    return IntakeRunner(
        settings,
        LLMService(settings, fake=FakeLLM(responses, tool_responses=tools)),
        router=ProviderRouter(provider),
    )


def start(provider, **kwargs):
    return runner(provider, **kwargs).start("fixture-test", "Backend Engineer, Bangalore")


def tool_reply(**updates):
    args = {"what": "Backend Engineer", "where": "Bengaluru", "country": "in", "page": 1}
    return AIMessage(
        content="",
        tool_calls=[{"name": "search_jobs", "args": args | updates, "id": "chosen"}],
    )


def test_direct_300_model_call_artifact_and_real_progress(monkeypatch, caplog):
    events = []
    monkeypatch.setattr(search, "get_stream_writer", lambda: events.append)
    caplog.set_level("INFO")
    provider = FixtureMarket(lambda query: jobs(600))
    state = start(provider, tools=[tool_reply()])
    assert state["reached_analysis"]
    assert state["plan"].title_variants == ["Backend Engineer", "Backend Developer"]
    assert state["relevant_count"] == state["fetched_count"] == 300
    assert state["removed_count"] == state["retry_count"] == 0
    assert [query.page for query in provider.calls] == [1, 2, 3, 4, 5, 6]
    assert len(state["raw_postings"]) == 300
    assert {item.source for item in state["postings"]} == {"test:fixture"}
    assert len(events) == 7
    assert all(
        event["type"] == "feed" and f"{total} fetched so far." in event["text"]
        for event, total in zip(events[1:], range(50, 301, 50), strict=True)
    )
    assert "Executing model-driven search call 1" in caplog.text
    assert "Executing deterministic fallback search call 2" in caplog.text


def test_one_broadening_reaches_118_and_records_scope(monkeypatch):
    events = []
    monkeypatch.setattr(search, "get_stream_writer", lambda: events.append)
    provider = FixtureMarket(lambda query: jobs(41 if query.max_days_old == 30 else 118))
    state = start(provider)

    assert state["retry_count"] == 1
    assert state["relevant_count"] == 118
    assert state["removed_count"] == state["fetched_count"] - 118
    assert state["posting_scopes"]["test:fixture:0"] == [0, 1]
    assert state["posting_scopes"]["test:fixture:117"] == [1]
    assert state["parsed"].role == "Backend Engineer"
    assert state["parsed"].city == state["plan"].location == "Bengaluru"
    assert state["reached_analysis"]
    (broaden,) = (event for event in events if event["type"] == "broadening")
    assert broaden["attempt"] == 2 and broaden["of"] == 3
    assert "41 in-market postings" in broaden["reason"]
    assert "Last 60 days" in broaden["added"]
    assert len({search.query_key(query) for query in provider.calls}) == len(provider.calls)


def test_niche_continues_after_two_and_keeps_original_scope():
    title = "Quantum Compiler Engineer"
    provider = FixtureMarket(lambda query: jobs(3, title=title))
    state = runner(provider).start("niche", f"{title}, Bangalore")
    assert state["retry_count"] == 2
    assert state["relevant_count"] == 3
    assert state["reached_analysis"]
    assert "3 in-market postings" in state["assumptions"][-1]
    assert state["parsed"].city == "Bengaluru"
    assert state["plan"].location == "Karnataka"
    assert [query.max_days_old for query in provider.calls] == [30, 60, 60]
    assert [entry["widened_location"] for entry in state["broaden_log"]] == [None, "Karnataka"]


def test_zero_results_terminal():
    state = start(FixtureMarket(lambda query: []))
    assert state["retry_count"] == 2
    assert state["status"] == "insufficient_data"
    assert state["suggestions"]
    assert state["brief"] is None
    assert not state["reached_analysis"]


@pytest.mark.parametrize("error", [ProviderError, ProviderRateLimited])
def test_all_calls_failed_are_recoverable(error):
    def fail(query):
        raise error()

    state = start(FixtureMarket(fail))
    assert state["status"] == "failed" and state["recoverable"]
    assert state["failure_code"] == error.code
    assert "Try again in a minute" in state["error_message"]
    assert state["retry_count"] == 0
    assert len(state["fetch_errors"]) == len(state["fetched_queries"]) == 2


@pytest.mark.parametrize("error", [ProviderTimeout, ProviderRateLimited])
def test_page_three_failure_keeps_successful_pages(error):
    def partial(query):
        if query.page == 3:
            raise error()
        return jobs(200)

    state = start(FixtureMarket(partial), max_fetch_tool_calls=3)
    assert state["relevant_count"] == 100
    assert state["reached_analysis"] and state["retry_count"] == 0
    assert state["fetch_errors"] == [error.user_message]
    assert state["successful_pages"] == 2


@pytest.mark.parametrize("args", [{"country": "jp"}, {"page": 0}, {"where": "Sydney"}])
def test_invalid_tool_calls_fall_back_without_querying_wrong_market(args):
    provider = FixtureMarket(lambda query: jobs(100))
    state = start(provider, tools=[tool_reply(**args)])
    assert state["relevant_count"] == 100
    assert all(query.country == "in" and query.page >= 1 for query in provider.calls)
    assert all(query.where == "Bengaluru" for query in provider.calls)


def test_duplicate_heavy_data_and_neighbor_counts():
    def mixed(query):
        relevant = jobs(100, title="Backend Developer")
        duplicates = relevant[:50] * 2
        return [
            *relevant,
            *duplicates,
            *jobs(6, title="Sales Manager", offset=200),
            *jobs(4, city="Mysore", offset=206),
            *jobs(2, city="London", country="GB", offset=210),
        ]

    state = start(FixtureMarket(mixed))
    assert state["relevant_count"] == 100
    assert len(state["outside_market"]) == 4
    assert len(state["postings"]) == 100
    assert state["stats"].demand.postings_n == 100
    market_ids = set(state["stats"].evidence["demand.postings_n"])
    assert market_ids.isdisjoint(posting.id for posting in state["outside_market"])
    assert state["fetched_count"] == 292 and state["removed_count"] == 188
    assert state["dedupe_report"]["provider_id"] == 180
    assert state["dedupe_report"]["off_target_title"] == 6
    assert state["dedupe_report"]["outside_country"] == 2
    assert state["retry_count"] == 0


def test_pagination_preserves_offset_when_fitting_final_page_to_cap():
    provider = FixtureMarket(lambda query: jobs(500))
    state = start(provider, max_postings_fetch=75)
    assert [(q.page, q.results_per_page) for q in provider.calls] == [(1, 50), (3, 25)]
    assert state["fetched_count"] == state["relevant_count"] == 75
    assert state["removed_count"] == 0


def test_per_round_call_and_total_posting_caps():
    def batch(query):
        return jobs(500, offset=query.max_days_old * 500)

    provider = FixtureMarket(batch)
    state = start(provider, max_fetch_tool_calls=1, max_postings_fetch=75)
    assert state["retry_count"] == 1
    assert [query.results_per_page for query in provider.calls] == [50, 25]
    assert state["fetched_count"] == 75
    assert state["reached_analysis"]
    assert "75 in-market postings" in state["assumptions"][-1]


def test_route_threshold_and_exhaustion_are_pure():
    state = {"status": "running", "relevant_count": 100, "retry_count": 0, "fetched_count": 100}
    assert route_enough(state, 100, 2, 500) == "analyse"
    state["relevant_count"] = 99
    before = deepcopy(state)
    assert route_enough(state, 100, 2, 500) == "broaden"
    assert state == before
    assert route_enough({**state, "retry_count": 2}, 100, 2, 500) == "analyse"
    assert route_enough({**state, "retry_count": 2, "relevant_count": 0}, 100, 2, 500) == (
        "insufficient_data"
    )


def test_same_thread_clarification_passes_labels_to_search():
    provider = FixtureMarket(
        lambda query: jobs(100, title="Software Engineer", city="Dallas-Fort Worth", country="US"),
    )
    text = "Engineer, Texas"
    parsed = ParsedRequest(role="Engineer", location_text="Texas")
    option_ids = {"Software Engineer": "software", "Dallas–Fort Worth": "dallas_fort_worth"}
    questions = default_questions(check_scope(parsed, text))
    for question in questions:
        for option in question.options:
            option.value = option_ids.get(option.label, option.value)
    workflow = runner(provider, responses=[parsed, QuestionSet(questions=questions)])
    paused = workflow.start("clarification", text)
    assert paused["status"] == "needs_input"
    assert not provider.calls
    resumed = workflow.resume(
        "clarification",
        ClarifyAnswers(answers={"role": "software", "location": "dallas_fort_worth"}),
    )
    assert resumed["reached_analysis"] and resumed["relevant_count"] == 100
    assert resumed["fetched_queries"][0].what == "Software Engineer"
    assert resumed["fetched_queries"][0].where == "Dallas–Fort Worth"


def test_model_plan_cannot_change_scope_or_add_unrelated_titles():
    parsed = ParsedRequest(role="Backend Engineer", location_text="Bangalore")
    proposed = SearchPlan(
        title_variants=[
            "Sales Engineer",
            "Civil Engineer",
            "Junior Backend Engineer",
            "Backend Developer",
        ],
        location="Austin",
        country_code="US",
        max_days_old=180,
        target_postings=1000,
        queries=[SearchQuery(what="Sales Engineer", where="Austin", country="us")],
        rationale="Search job postings.",
    )
    provider = FixtureMarket(lambda query: jobs(300))
    state = runner(provider, responses=[parsed, proposed]).start(
        "scope-guard",
        "Backend Engineer, Bangalore",
    )
    assert state["plan"].title_variants == ["Backend Engineer", "Backend Developer"]
    assert state["plan"].target_postings == 300
    assert all(query.country == "in" and query.where == "Bengaluru" for query in provider.calls)
    assert all(query.max_days_old == 30 for query in provider.calls)
