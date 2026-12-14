import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http import HTTPStatus
from uuid import uuid4

from langgraph.types import Command
from langsmith import tracing_context
from pydantic import TypeAdapter

from app.agent.graph import _config, build_graph, initial_state
from app.config import Settings
from app.errors import ScoutError
from app.logging import SecretRedactionFilter
from app.models.domain import ClarifyAnswers, ParsedRequest
from app.models.events import InterruptClarify, RunEvent, RunStatus, Step, StepStatus
from app.services.llm import LLMService
from app.services.run_metrics import save_run_metrics
from app.tools.adzuna import AdzunaClient
from app.tools.providers import ProviderRouter

from .storage import BriefStore

logger = logging.getLogger(__name__)
EVENT = TypeAdapter(RunEvent)
STEPS: tuple[Step, ...] = ("understand", "plan", "fetch", "dedupe", "analyse", "report")
WEIGHTS = (0, 15, 25, 65, 75, 90)
STAGES = {
    "intake_parse": 0,
    "generate_questions": 0,
    "ask_user": 0,
    "apply_answers": 0,
    "plan_search": 1,
    "fetch_postings": 2,
    "broaden_search": 2,
    "dedupe_filter": 3,
    "split_batches": 4,
    "analyse_batch": 4,
    "merge_features": 4,
    "compute_stats": 4,
    "write_brief": 5,
    "finalise": 5,
}
DETAILS = (
    "Reading the hiring request.",
    "Planning searches.",
    "Collecting job postings.",
    "Removing duplicates and off-target postings.",
    "Analysing the sample.",
    "Writing and validating the brief.",
)
TERMINAL = {"completed", "insufficient_data", "failed", "cancelled"}


class RunExpired(ScoutError):
    code = "run_expired"
    user_message = "This run is unavailable or has expired. Start a new research run."
    status_code = HTTPStatus.NOT_FOUND
    recoverable = True


class RunBusy(ScoutError):
    code = "run_capacity"
    user_message = "All research slots are busy. Try again shortly."
    status_code = HTTPStatus.TOO_MANY_REQUESTS
    recoverable = True


class NotPaused(ScoutError):
    code = "run_not_paused"
    user_message = "This run is no longer waiting for clarification."
    status_code = HTTPStatus.CONFLICT


def recap(parsed: ParsedRequest) -> list[dict]:
    fields = {
        "role": parsed.role,
        "location": parsed.city or parsed.location_text,
        "currency": parsed.currency,
        "seniority": parsed.seniority,
        "work_mode": parsed.work_mode,
    }
    return [
        {
            "key": key,
            "label": value if value and value != "any" else "Unknown",
            "known": bool(value and value != "any"),
        }
        for key, value in fields.items()
    ]


@dataclass
class Run:
    id: str
    request_text: str
    started_at: datetime
    started: float
    synthetic: bool
    remaining: float
    status: RunStatus = "running"
    events: list[RunEvent] = field(default_factory=list)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    percent: int = 0
    stage: int = 0
    steps: list[StepStatus] = field(default_factory=lambda: ["todo"] * len(STEPS))
    tokens: list[dict] = field(default_factory=lambda: recap(ParsedRequest()))
    pending: InterruptClarify | None = None
    brief_id: str | None = None
    finished: float | None = None
    pause_deadline: float | None = None
    paused_at: float | None = None
    clarification_wait: float = 0.0
    metrics_saved: bool = False
    llm_calls: int = 0
    expiry: asyncio.TimerHandle | None = None
    task: asyncio.Task | None = None

    def elapsed(self) -> int:
        now = self.finished if self.finished is not None else asyncio.get_running_loop().time()
        return int((now - self.started) * 1000)

    def emit(self, kind: str, **payload) -> RunEvent:
        event = EVENT.validate_python(
            {
                "type": kind,
                "run_id": self.id,
                "seq": len(self.events) + 1,
                "ts": datetime.now(UTC),
                **payload,
            }
        )
        self.events.append(event)
        self.changed.set()
        self.changed = asyncio.Event()
        return event

    def finish(self, status: RunStatus, **payload) -> None:
        if self.status in TERMINAL:
            return
        self.status = status
        self.pending = None
        self.finished = asyncio.get_running_loop().time()
        if self.expiry:
            self.expiry.cancel()
        self.emit(f"run.{status}", **payload)

    def progress(self, percent: int) -> None:
        self.percent = max(self.percent, percent)
        self.emit(
            "progress", percent=self.percent, step_index=self.stage + 1, elapsed_ms=self.elapsed()
        )

    def step(self, index: int, status: StepStatus) -> None:
        if self.steps[index] == status:
            return
        self.steps[index] = status
        self.emit("step.update", step=STEPS[index], status=status, detail=DETAILS[index])

    def enter(self, index: int) -> None:
        if index != self.stage and self.steps[self.stage] == "active":
            self.step(self.stage, "done")
        self.stage = index
        if self.steps[index] != "active":
            self.step(index, "active")
            self.progress(WEIGHTS[index])

    def snapshot(self) -> dict:
        terminal = self.events[-1] if self.status in TERMINAL else None
        return {
            "run_id": self.id,
            "status": self.status,
            "started_at": self.started_at,
            "tokens": self.tokens,
            "steps": [
                {"step": step, "status": status, "detail": detail}
                for step, status, detail in zip(STEPS, self.steps, DETAILS, strict=True)
            ],
            "percent": self.percent,
            "step_index": self.stage + 1,
            "elapsed_ms": self.elapsed(),
            "questions": self.pending.questions if self.pending else [],
            "parsed_so_far": self.pending.parsed_so_far if self.pending else None,
            "original_text": self.request_text,
            "brief_id": self.brief_id,
            "synthetic": self.synthetic,
            "llm_calls": self.llm_calls,
            "terminal_event": terminal,
        }

    async def stream(self, cursor: int, heartbeat: float) -> AsyncIterator[str]:
        while True:
            # Observe the event list and capture its next notification without yielding control.
            while cursor < len(self.events):
                event = self.events[cursor]
                cursor = event.seq
                yield f"id: {event.seq}\nevent: {event.type}\ndata: {event.model_dump_json()}\n\n"
            if self.status in TERMINAL:
                return
            changed = self.changed
            try:
                await asyncio.wait_for(changed.wait(), heartbeat)
            except TimeoutError:
                yield ": heartbeat\n\n"


class RunManager:
    """All mutations and transitions are owned by the application's event loop."""

    def __init__(
        self,
        settings: Settings,
        *,
        router: ProviderRouter | None = None,
        llm: LLMService | None = None,
    ):
        self.settings = settings
        self.store = BriefStore(settings.data_dir)
        self.llm = llm or LLMService(settings)
        self.router = router or ProviderRouter(AdzunaClient(settings, None, market_fixtures=True))
        self.graph = build_graph(self.llm, settings, managed=True, router=self.router)
        self.redaction = SecretRedactionFilter(settings.api_secrets())
        self.runs: dict[str, Run] = {}
        self.tasks: set[asyncio.Task] = set()

    def get(self, run_id: str) -> Run:
        if (run := self.runs.get(run_id)) is None:
            raise RunExpired()
        if (
            run.status == "needs_input"
            and run.pause_deadline is not None
            and asyncio.get_running_loop().time() >= run.pause_deadline
        ):
            self.expire(run)
            raise RunExpired()
        return run

    def check_capacity(self) -> None:
        if (
            sum(run.status == "running" for run in self.runs.values())
            >= self.settings.max_active_runs
        ):
            raise RunBusy()

    def start(self, request_text: str) -> Run:
        self.check_capacity()
        request_text = self.redaction.redact(request_text)
        run = Run(
            uuid4().hex,
            request_text,
            datetime.now(UTC),
            asyncio.get_running_loop().time(),
            self.settings.use_fixtures,
            self.settings.run_timeout_s,
        )
        self.runs[run.id] = run
        logger.info("Research run started", extra={"run_id": run.id})
        run.emit("run.started", started_at=run.started_at)
        self.launch(run, initial_state(run.id, request_text))
        return run

    def resume(self, run: Run, answers: ClarifyAnswers) -> None:
        if run.status != "needs_input":
            raise NotPaused()
        self.check_capacity()
        if run.expiry:
            run.expiry.cancel()
        self.end_pause(run)
        run.pending = None
        run.pause_deadline = None
        run.status = "running"
        safe_answers = {
            self.redaction.redact(key): self.redaction.redact(value) if value is not None else None
            for key, value in answers.answers.items()
        }
        answers = answers.model_copy(
            update={
                "answers": safe_answers,
                "free_text": self.redaction.redact(answers.free_text)
                if answers.free_text
                else None,
            }
        )
        self.launch(run, Command(resume=answers.model_dump(mode="json")))

    def stop(self, run: Run) -> None:
        if run.status in TERMINAL:
            return
        self.end_pause(run)
        self.llm.stop_run(run.id)
        run.finish("cancelled")
        if run.task and not run.task.done():
            run.task.cancel()
        else:
            self.schedule(self.cleanup(run))

    def expire(self, run: Run) -> None:
        if run.status == "needs_input":
            self.end_pause(run)
            run.finish(
                "failed", code="run_expired", message=RunExpired.user_message, recoverable=True
            )
            del self.runs[run.id]
            self.schedule(self.cleanup(run))

    def schedule(self, coroutine) -> asyncio.Task:
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    def launch(self, run: Run, graph_input) -> None:
        run.task = self.schedule(self.execute(run, graph_input))

    def custom(self, run: Run, event: dict) -> None:
        kind = event["type"]
        if kind == "fetch.count":
            fraction = min(1, event["postings"] / self.settings.target_postings)
            run.progress(WEIGHTS[2] + int(39 * fraction))
        elif kind in {"feed", "broadening"}:
            data = {key: value for key, value in event.items() if key != "type"}
            if kind == "feed":
                data["text"] = self.redaction.redact(data["text"])
            run.emit(kind, **data)

    def observe(self, run: Run, chunk: dict) -> None:
        data = chunk["data"]
        if chunk["type"] == "custom":
            self.custom(run, data)
        elif chunk["type"] == "tasks" and "input" in data:
            if (stage := STAGES.get(data["name"])) is not None:
                run.enter(stage)
        elif chunk["type"] == "updates":
            for update in data.values():
                if isinstance(update, dict) and "llm_calls" in update:
                    run.llm_calls = max(run.llm_calls, update["llm_calls"])
            for update in (data.get("intake_parse"), data.get("apply_answers")):
                if update and update.get("parsed") is not None:
                    parsed = update["parsed"]
                    run.tokens = recap(parsed)
                    run.emit("recap", tokens=run.tokens)

    def resolve(self, run: Run, checkpoint, deadline: float) -> None:
        if checkpoint.interrupts:
            interrupt = checkpoint.interrupts[0].value
            run.pending = run.emit(
                "interrupt.clarify",
                questions=interrupt["questions"],
                parsed_so_far=interrupt["parsed"],
                original_text=interrupt["original_text"],
            )
            run.status = "needs_input"
            loop = asyncio.get_running_loop()
            run.paused_at = loop.time()
            run.pause_deadline = run.paused_at + self.settings.pause_timeout_s
            run.expiry = loop.call_at(run.pause_deadline, self.expire, run)
            return
        state = checkpoint.values
        status = state["status"]
        if status == "completed":
            brief = state["brief"]
            clock = asyncio.get_running_loop().time
            self.store.save(brief, expired=lambda: clock() >= deadline)
            run.brief_id = brief.brief_id
            run.step(5, "done")
            run.progress(100)
            run.finish("completed", brief_id=brief.brief_id)
        elif status == "insufficient_data":
            run.finish(status, message=state["error_message"], suggestions=state["suggestions"])
        else:
            run.finish(
                "failed",
                code=state.get("failure_code") or "research_failed",
                message=self.redaction.redact(
                    state.get("error_message") or ScoutError.user_message
                ),
                recoverable=state.get("recoverable", False),
            )

    async def execute(self, run: Run, graph_input) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + run.remaining
        config = _config(run.id, self.settings.batch_concurrency)
        try:
            async with asyncio.timeout_at(deadline):
                with tracing_context(enabled=False):
                    stream = self.graph.astream(
                        graph_input,
                        config,
                        stream_mode=["updates", "custom", "tasks"],
                        version="v2",
                    )
                    async with aclosing(stream):
                        async for chunk in stream:
                            if run.status != "running":
                                return
                            self.observe(run, chunk)
                    checkpoint = await self.graph.aget_state(config)
                if run.status == "running":
                    if loop.time() >= deadline:
                        raise TimeoutError
                    self.resolve(run, checkpoint, deadline)
        except TimeoutError:
            self.llm.stop_run(run.id)
            run.finish(
                "failed",
                code="run_timeout",
                message="Research timed out. Please try again.",
                recoverable=True,
            )
        except asyncio.CancelledError:
            run.finish("cancelled")
            raise
        except Exception as error:
            logger.error(
                "Research execution failed (%s)", type(error).__name__, extra={"run_id": run.id}
            )
            run.finish(
                "failed", code="research_failed", message=ScoutError.user_message, recoverable=True
            )
        finally:
            run.remaining = max(0, deadline - loop.time())
            if run.status in TERMINAL:
                await self.cleanup(run)

    @staticmethod
    def end_pause(run: Run) -> None:
        if run.paused_at is not None:
            run.clarification_wait += asyncio.get_running_loop().time() - run.paused_at
            run.paused_at = None

    async def cleanup(self, run: Run) -> None:
        if run.metrics_saved:
            return
        run.metrics_saved = True
        try:
            snapshot = await self.graph.aget_state(_config(run.id, self.settings.batch_concurrency))
            save_run_metrics(
                self.settings.data_dir,
                run.id,
                self.llm,
                self.router.primary,
                snapshot.values,
                run.elapsed() / 1000,
                run.clarification_wait,
                run.status,
            )
        finally:
            await self.graph.checkpointer.adelete_thread(run.id)

    async def close(self) -> None:
        for run in self.runs.values():
            self.stop(run)
        await asyncio.gather(*self.tasks, return_exceptions=True)
