from datetime import UTC, datetime
from functools import partial
from threading import BoundedSemaphore

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from langsmith import tracing_context

from app.agent.nodes.analysis import (
    analyse_batch,
    compute_stats,
    merge_features,
    split_batches,
)
from app.agent.nodes.brief import finalise, write_brief
from app.agent.nodes.clarify import apply_answers, ask_user, generate_questions
from app.agent.nodes.intake import EMPTY_REQUEST_MESSAGE, intake_parse
from app.agent.nodes.search import (
    broaden_search,
    dedupe_filter,
    fetch_postings,
    fetch_postings_async,
    insufficient_data,
    plan_search,
)
from app.agent.prompts.analysis import PostingInput
from app.agent.routing import (
    dispatch_batches,
    route_after_intake,
    route_enough,
    route_finalise,
    route_report,
)
from app.agent.state import ScoutState
from app.config import Settings
from app.errors import ScoutError
from app.models.brief import Brief, StatsBundle
from app.models.domain import (
    ClarifyAnswers,
    ClarifyQuestion,
    JobPosting,
    ParsedRequest,
    PostingFeatures,
    SearchPlan,
    SearchQuery,
)
from app.services.llm import LLMService
from app.tools.adzuna import AdzunaClient
from app.tools.providers import ProviderRouter


def plan_stub(_: ScoutState) -> dict:
    return {"reached_plan": True}


def build_graph(
    llm: LLMService,
    settings: Settings,
    *,
    router: ProviderRouter | None = None,
    intake_only: bool = False,
    managed: bool = False,
):
    builder = StateGraph(ScoutState)
    builder.add_node("intake_parse", partial(intake_parse, llm=llm))
    builder.add_node(
        "generate_questions",
        partial(generate_questions, llm=llm, limit=settings.max_clarify_questions),
    )
    builder.add_node("ask_user", ask_user)
    builder.add_node("apply_answers", partial(apply_answers, llm=llm))
    plan_node = "plan_stub" if intake_only else "plan_search"
    if intake_only:
        builder.add_node(plan_node, plan_stub)
        builder.add_edge(plan_node, END)
    else:
        router = router or ProviderRouter(AdzunaClient(settings, None, market_fixtures=True))
        builder.add_node(plan_node, partial(plan_search, llm=llm, settings=settings))
        builder.add_node(
            "fetch_postings",
            partial(
                fetch_postings_async if managed else fetch_postings,
                llm=llm,
                settings=settings,
                router=router,
            ),
        )
        builder.add_node("dedupe_filter", dedupe_filter)
        builder.add_node("broaden_search", broaden_search)
        add_analysis_nodes(builder, llm, settings)
        builder.add_node("write_brief", partial(write_brief, settings=settings, llm=llm))
        builder.add_node("finalise", partial(finalise, settings=settings, persist=not managed))
        builder.add_conditional_edges(
            "compute_stats", route_report, {"write": "write_brief", "stop": END}
        )
        builder.add_conditional_edges(
            "write_brief", route_finalise, {"finalise": "finalise", "stop": END}
        )
        builder.add_edge("finalise", END)
        builder.add_node("insufficient_data", insufficient_data)
        builder.add_conditional_edges(
            plan_node, route_after_plan, {"fetch": "fetch_postings", "failed": END}
        )
        builder.add_edge("fetch_postings", "dedupe_filter")
        builder.add_conditional_edges(
            "dedupe_filter",
            partial(
                route_enough,
                minimum=settings.min_relevant_postings,
                max_retries=settings.max_broaden_retries,
                max_fetched=settings.max_postings_fetch,
            ),
            {
                "analyse": "split_batches",
                "broaden": "broaden_search",
                "insufficient_data": "insufficient_data",
                "failed": END,
            },
        )
        builder.add_edge("broaden_search", "fetch_postings")
        builder.add_edge("insufficient_data", END)
    builder.add_edge(START, "intake_parse")
    builder.add_conditional_edges(
        "intake_parse",
        route_after_intake,
        {"clarify": "generate_questions", "plan": plan_node, "failed": END},
    )
    builder.add_edge("generate_questions", "ask_user")
    builder.add_edge("ask_user", "apply_answers")
    builder.add_edge("apply_answers", plan_node)
    serialiser = JsonPlusSerializer(
        allowed_msgpack_modules=[
            (model.__module__, model.__name__)
            for model in (
                ParsedRequest,
                ClarifyQuestion,
                ClarifyAnswers,
                JobPosting,
                SearchPlan,
                SearchQuery,
                PostingInput,
                PostingFeatures,
                StatsBundle,
                Brief,
            )
        ]
    )
    return builder.compile(checkpointer=MemorySaver(serde=serialiser))


def add_analysis_nodes(builder: StateGraph, llm: LLMService, settings: Settings) -> None:
    limiter = BoundedSemaphore(settings.batch_concurrency)
    builder.add_node("split_batches", partial(split_batches, settings=settings))
    builder.add_node("analyse_batch", partial(analyse_batch, llm=llm, limiter=limiter))
    builder.add_node("merge_features", merge_features)
    builder.add_node("compute_stats", partial(compute_stats, settings=settings))
    builder.add_conditional_edges(
        "split_batches", dispatch_batches, ["analyse_batch", "merge_features"]
    )
    builder.add_edge("analyse_batch", "merge_features")
    builder.add_edge("merge_features", "compute_stats")


def analyse_postings(
    settings: Settings,
    llm: LLMService,
    run_id: str,
    parsed: ParsedRequest,
    postings: list[JobPosting],
) -> dict:
    """Run the normal analysis nodes on already scoped fixture rows, bypassing provider search."""
    builder = StateGraph(ScoutState)
    add_analysis_nodes(builder, llm, settings)
    builder.add_edge(START, "split_batches")
    builder.add_edge("compute_stats", END)
    with tracing_context(enabled=False):
        return builder.compile().invoke(
            {
                "run_id": run_id,
                "parsed": parsed,
                "postings": postings,
                "removed_count": 0,
                "started_at": datetime.now(UTC).isoformat(),
                "assumptions": [],
                "llm_calls": 0,
                "status": "running",
                "dedupe_report": {},
            },
            {"max_concurrency": settings.batch_concurrency},
        )


def route_after_plan(state: ScoutState) -> str:
    return "failed" if state["status"] == "failed" else "fetch"


def _config(run_id: str, concurrency: int) -> RunnableConfig:
    return {"configurable": {"thread_id": run_id}, "max_concurrency": concurrency}


def initial_state(run_id: str, text: str) -> ScoutState:
    return {
        "run_id": run_id,
        "request_text": text,
        "parsed": ParsedRequest(),
        "questions": [],
        "answers": None,
        "clarify_rounds": 0,
        "assumptions": [],
        "qa_log": [],
        "plan": None,
        "raw_postings": [],
        "postings": [],
        "dedupe_report": {},
        "fetch_errors": [],
        "retry_count": 0,
        "broaden_log": [],
        "analysis_batches": [],
        "batch_features": [],
        "batch_notes": [],
        "features_by_id": {},
        "stats": None,
        "brief": None,
        "status": "running",
        "started_at": datetime.now(UTC).isoformat(),
        "llm_calls": 0,
        "error_message": None,
        "reached_plan": False,
        "fetched_queries": [],
        "successful_pages": 0,
        "provider_budget_exhausted": False,
        "posting_scopes": {},
        "fetched_count": 0,
        "removed_count": 0,
        "relevant_count": 0,
        "outside_market": [],
        "suggestions": [],
        "reached_analysis": False,
        "failure_code": None,
        "recoverable": False,
    }


class IntakeRunner:
    def __init__(
        self,
        settings: Settings,
        llm: LLMService | None = None,
        *,
        router: ProviderRouter | None = None,
        intake_only: bool = False,
    ) -> None:
        self.concurrency = settings.batch_concurrency
        self.graph = build_graph(
            llm or LLMService(settings), settings, router=router, intake_only=intake_only
        )

    def start(self, run_id: str, text: str) -> dict:
        text = text.strip()
        if not text:
            raise ScoutError(code="empty_request", user_message=EMPTY_REQUEST_MESSAGE)
        config = _config(run_id, self.concurrency)
        if self.graph.get_state(config).values:
            raise ScoutError(code="duplicate_run", user_message="That run already exists.")
        state = initial_state(run_id, text)
        with tracing_context(enabled=False):
            return self.graph.invoke(state, config)

    def resume(self, run_id: str, answers: ClarifyAnswers) -> dict:
        config = _config(run_id, self.concurrency)
        checkpoint = self.graph.get_state(config)
        if not checkpoint.values:
            raise ScoutError(code="unknown_run", user_message="That research run was not found.")
        if not checkpoint.interrupts or "ask_user" not in checkpoint.next:
            raise ScoutError(code="not_paused", user_message="That run is not waiting for answers.")
        with tracing_context(enabled=False):
            return self.graph.invoke(Command(resume=answers.model_dump(mode="json")), config)
