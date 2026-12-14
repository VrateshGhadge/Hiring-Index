from datetime import UTC, datetime
from functools import partial

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from langsmith import tracing_context

from app.agent.nodes.clarify import apply_answers, ask_user, generate_questions
from app.agent.nodes.intake import EMPTY_REQUEST_MESSAGE, intake_parse
from app.agent.routing import route_after_intake
from app.agent.state import ScoutState
from app.config import Settings
from app.errors import ScoutError
from app.models.domain import ClarifyAnswers, ClarifyQuestion, ParsedRequest
from app.services.llm import LLMService


def plan_stub(_: ScoutState) -> dict:
    return {"reached_plan": True}


def build_graph(llm: LLMService, settings: Settings):
    builder = StateGraph(ScoutState)
    builder.add_node("intake_parse", partial(intake_parse, llm=llm))
    builder.add_node(
        "generate_questions",
        partial(generate_questions, llm=llm, limit=settings.max_clarify_questions),
    )
    builder.add_node("ask_user", ask_user)
    builder.add_node("apply_answers", partial(apply_answers, llm=llm))
    builder.add_node("plan_stub", plan_stub)
    builder.add_edge(START, "intake_parse")
    builder.add_conditional_edges(
        "intake_parse",
        route_after_intake,
        {"clarify": "generate_questions", "plan": "plan_stub", "failed": END},
    )
    builder.add_edge("generate_questions", "ask_user")
    builder.add_edge("ask_user", "apply_answers")
    builder.add_edge("apply_answers", "plan_stub")
    builder.add_edge("plan_stub", END)
    serialiser = JsonPlusSerializer(
        allowed_msgpack_modules=[
            (model.__module__, model.__name__)
            for model in (ParsedRequest, ClarifyQuestion, ClarifyAnswers)
        ]
    )
    return builder.compile(checkpointer=MemorySaver(serde=serialiser))


def _config(run_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": run_id}}


class IntakeRunner:
    def __init__(self, settings: Settings, llm: LLMService | None = None) -> None:
        self.graph = build_graph(llm or LLMService(settings), settings)

    def start(self, run_id: str, text: str) -> dict:
        text = text.strip()
        if not text:
            raise ScoutError(code="empty_request", user_message=EMPTY_REQUEST_MESSAGE)
        config = _config(run_id)
        if self.graph.get_state(config).values:
            raise ScoutError(code="duplicate_run", user_message="That run already exists.")
        state: ScoutState = {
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
            "batch_features": [],
            "stats": None,
            "brief": None,
            "status": "running",
            "started_at": datetime.now(UTC).isoformat(),
            "llm_calls": 0,
            "error_message": None,
            "reached_plan": False,
        }
        with tracing_context(enabled=False):
            return self.graph.invoke(state, config)

    def resume(self, run_id: str, answers: ClarifyAnswers) -> dict:
        config = _config(run_id)
        checkpoint = self.graph.get_state(config)
        if not checkpoint.values:
            raise ScoutError(code="unknown_run", user_message="That research run was not found.")
        if not checkpoint.interrupts or "ask_user" not in checkpoint.next:
            raise ScoutError(code="not_paused", user_message="That run is not waiting for answers.")
        with tracing_context(enabled=False):
            return self.graph.invoke(Command(resume=answers.model_dump(mode="json")), config)
