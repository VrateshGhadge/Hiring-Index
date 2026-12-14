import logging
import re
from collections.abc import Callable, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from random import uniform
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Literal, TypeVar

import httpx
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.tools import BaseTool
from langchain_openai import ChatOpenAI
from langsmith import tracing_context
from openai import (
    APIConnectionError,
    APIResponseValidationError,
    APIStatusError,
    ContentFilterFinishReasonError,
    LengthFinishReasonError,
)
from pydantic import BaseModel, SecretStr, ValidationError

from app.config import Settings
from app.errors import LLMAccessError, LLMAuthenticationError, LLMOutputError, LLMRateLimited
from app.logging import SecretRedactionFilter

ModelKind = Literal["main", "fast", "fallback"]
Schema = TypeVar("Schema", bound=BaseModel)
logger = logging.getLogger(__name__)
MAX_INPUT_CHARS = 12_000
TERMINAL_ERRORS = {401: LLMAuthenticationError, 403: LLMAccessError, 429: LLMRateLimited}
SENSITIVE_HEADER = re.compile(
    r"""(?i)["']?\b(?:authorization|proxy-authorization|cookie|set-cookie|x-api-key"""
    r"""|api[_ -]?key|token|password|[\w-]+(?:token|secret|credential))["']?\s*[:=].*"""
)
CREDENTIAL = re.compile(r"(?i)\b(?:sk-[\w-]{8,}|bearer\s+[\w.~+/=\-]+)")


def provider_diagnostics(error: APIStatusError, settings: Settings) -> dict[str, str | int]:
    """Only log allowlisted fields, never the request or raw error payload."""
    body = error.body if isinstance(error.body, dict) else {}
    payload = body.get("error", body)
    payload = payload if isinstance(payload, dict) else {}
    metadata = payload.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    headers = error.response.headers
    redactor = SecretRedactionFilter(settings.api_secrets())
    details: dict[str, str | int] = {"http_status": error.status_code}
    for key, value in {
        "upstream_message": payload.get("message"),
        "provider": metadata.get("provider_name")
        or metadata.get("provider")
        or headers.get("x-openrouter-provider"),
        "request_id": error.request_id
        or headers.get("x-openrouter-request-id")
        or metadata.get("request_id"),
        "retry_after": headers.get("retry-after"),
    }.items():
        if isinstance(value, str) and value.strip():
            clean = " ".join(redactor.redact(value).split())
            details[key] = CREDENTIAL.sub("[REDACTED]", SENSITIVE_HEADER.sub("[REDACTED]", clean))[
                :500
            ]
    return details


class StructuredOutputRejected(ValueError):
    """Caller-supplied feedback about a schema-valid model response."""


@dataclass
class CallBudget:
    calls: int = 0
    soft_limit: int = 8
    hard_limit: int = 10

    def take(self, *, fallback: bool) -> None:
        # Reserve the last calls for recoveries. The hard ceiling counts all attempts.
        if self.calls >= self.hard_limit or (not fallback and self.calls >= self.soft_limit):
            raise LLMOutputError(user_message="The model call budget for this run was reached.")
        self.calls += 1


def get_llm(
    kind: ModelKind, settings: Settings | None = None, *, http_client: httpx.Client | None = None
) -> ChatOpenAI:
    settings = settings or Settings()
    names = {
        "main": settings.openrouter_model,
        "fast": settings.openrouter_fast_model,
        "fallback": settings.openrouter_fallback_model,
    }
    return ChatOpenAI(
        model=names[kind],
        api_key=SecretStr(settings.require_openrouter_key()),
        base_url="https://openrouter.ai/api/v1",
        timeout=settings.http_timeout_s,
        max_retries=0,
        max_tokens=1800,
        http_client=http_client or httpx.Client(follow_redirects=False),
        disabled_params={"parallel_tool_calls": None},
        extra_body={"provider": {"require_parameters": True, "allow_fallbacks": False}},
    )


class FakeLLM:
    """Inject canned Pydantic results or exceptions without a provider client."""

    def __init__(
        self,
        responses: Sequence[BaseModel | Exception] = (),
        *,
        tool_responses: Sequence[AIMessage] = (),
    ) -> None:
        self.responses = iter(responses)
        self.tool_responses = iter(tool_responses)
        self.calls: list[tuple[ModelKind, type[BaseModel], list[BaseMessage]]] = []

    def invoke(self, kind: ModelKind, messages: list[BaseMessage], schema: type[Schema]) -> Schema:
        self.calls.append((kind, schema, messages))
        try:
            response = next(self.responses)
        except StopIteration:
            from app.agent.fake_intake import fixture_response

            response = fixture_response(messages, schema)
        if isinstance(response, Exception):
            raise response
        data = (
            response.model_dump(exclude_unset=True) if isinstance(response, BaseModel) else response
        )
        return schema.model_validate(data)


@dataclass
class ModelAttempt:
    model: str
    node: str
    retry: bool
    fallback: bool
    simulated: bool
    input_tokens_estimate: int
    output_tokens_estimate: int = 0
    status: str = "in_flight"


def retry_after_seconds(value: str | None) -> float:
    if not value:
        return 0
    try:
        return max(0, int(value))
    except ValueError:
        try:
            return max(
                0,
                (parsedate_to_datetime(value).astimezone(UTC) - datetime.now(UTC)).total_seconds(),
            )
        except (TypeError, ValueError, OverflowError):
            return 0


class LLMService:
    def __init__(
        self,
        settings: Settings,
        *,
        fake: FakeLLM | None = None,
        factory: Callable[[ModelKind], ChatOpenAI] | None = None,
    ) -> None:
        self.settings = settings
        self.fake = fake if fake is not None else FakeLLM() if settings.use_fake_llm else None
        self.factory = factory or (lambda kind: get_llm(kind, settings))
        self.models: dict[ModelKind, ChatOpenAI] = {}
        self.model_lock = Lock()
        self.attempt_lock = Lock()
        self.attempts: dict[str, list[ModelAttempt]] = {}
        self.provider_slots = BoundedSemaphore(settings.llm_provider_concurrency)
        self.closed_runs: set[str] = set()
        self.cooldown_until = 0.0
        self.rate_limit_streak = 0

    @contextmanager
    def attempt(self, kind, messages, budget, run_id, node, retry=False):
        # All graphs on this service share provider concurrency and a cooldown after 429.
        with self.provider_slots:
            with self.attempt_lock:
                if run_id in self.closed_runs:
                    raise LLMOutputError(code="run_cancelled")
                records = self.attempts.setdefault(run_id, []) if run_id else []
                total_limit = self.settings.llm_request_budget
                if node != "write_brief":
                    # Keep two requests for a narrative and recovery.
                    total_limit -= 2
                if node not in {"write_brief", "analyse_batch"}:
                    # Leave analysis headroom even when planning/search had retries.
                    total_limit -= 3
                if run_id and len(records) >= total_limit:
                    raise LLMOutputError(
                        code="llm_budget_exhausted",
                        user_message="The model call budget for this stage was reached.",
                    )
                if monotonic() < self.cooldown_until:
                    raise LLMRateLimited()
                budget.take(fallback=kind == "fallback")
                entry = ModelAttempt(
                    "FakeLLM"
                    if self.fake is not None
                    else getattr(
                        self.settings,
                        {
                            "main": "openrouter_model",
                            "fast": "openrouter_fast_model",
                            "fallback": "openrouter_fallback_model",
                        }[kind],
                    ),
                    node,
                    retry,
                    kind == "fallback",
                    self.fake is not None,
                    (sum(len(message.text.encode()) for message in messages) + 3) // 4,
                )
                records.append(entry)
            try:
                yield entry
            except BaseException as error:
                with self.attempt_lock:
                    entry.status = "failed"
                    if isinstance(error, APIStatusError) and error.status_code == 429:
                        now = monotonic()
                        if now >= self.cooldown_until:
                            self.rate_limit_streak += 1
                        penalty = min(30, 2 ** min(self.rate_limit_streak, 5)) + uniform(0, 0.5)
                        wait = max(
                            retry_after_seconds(error.response.headers.get("Retry-After")), penalty
                        )
                        self.cooldown_until = max(self.cooldown_until, now + wait)
                raise
            else:
                with self.attempt_lock:
                    entry.status = "succeeded"
                    if monotonic() >= self.cooldown_until:
                        self.rate_limit_streak = 0

    def stop_run(self, run_id: str) -> None:
        with self.attempt_lock:
            self.closed_runs.add(run_id)

    def metrics(self, run_id: str) -> list[dict]:
        with self.attempt_lock:
            return [asdict(entry) for entry in self.attempts.get(run_id, [])]

    def _model(self, kind: ModelKind) -> ChatOpenAI:
        with self.model_lock:
            if kind not in self.models:
                self.models[kind] = self.factory(kind)
            return self.models[kind]

    def _invoke(
        self,
        kind: ModelKind,
        messages: list[BaseMessage],
        schema: type[Schema],
        *,
        output_tokens: int | None = None,
    ) -> Schema:
        if self.fake is not None:
            return self.fake.invoke(kind, messages, schema)
        model = self._model(kind)
        if output_tokens is not None:
            model = model.model_copy(update={"max_tokens": output_tokens})
        with tracing_context(enabled=False):
            if model.model_name.partition(":")[0] == "meta/muse-ember-1.1":
                return model.with_structured_output(
                    schema, method="json_schema", strict=False
                ).invoke(messages)
            return model.with_structured_output(
                schema, method="function_calling", tool_choice="auto"
            ).invoke(messages)

    def choose_search_tools(
        self,
        messages: list[BaseMessage],
        search_tool: BaseTool,
        budget: CallBudget,
        *,
        run_id: str,
    ) -> AIMessage:
        try:
            with self.attempt("main", messages, budget, run_id, "fetch_postings") as entry:
                if self.fake is not None:
                    reply = next(self.fake.tool_responses, AIMessage(content=""))
                else:
                    with tracing_context(enabled=False):
                        reply = (
                            self._model("main")
                            .bind_tools([search_tool], tool_choice="auto")
                            .invoke(messages)
                        )
                entry.output_tokens_estimate = (len(reply.model_dump_json().encode()) + 3) // 4
                return reply
        except APIStatusError as exc:
            details = provider_diagnostics(exc, self.settings)
            logger.warning(
                "OpenRouter HTTP error",
                extra={
                    "run_id": run_id,
                    "node": "fetch_postings",
                    "provider_error": details,
                },
            )
            raise TERMINAL_ERRORS.get(exc.status_code, LLMOutputError)(details=details) from None
        except APIConnectionError:
            raise LLMOutputError() from None

    def structured_call(
        self,
        prompt_messages: Sequence[BaseMessage],
        schema: type[Schema],
        kind: ModelKind = "main",
        retries: int = 2,
        *,
        budget: CallBudget | None = None,
        run_id: str | None = None,
        node: str | None = None,
        allow_fallback: bool = True,
        validate_output: Callable[[Schema], None] | None = None,
    ) -> Schema:
        budget = budget or CallBudget()
        analysis = node == "analyse_batch"
        remaining = self.settings.analysis_input_bytes if analysis else MAX_INPUT_CHARS
        base = []
        for message in prompt_messages:
            text = message.content if isinstance(message.content, str) else message.text
            base.append(message.model_copy(update={"content": text[:remaining]}))
            remaining -= min(remaining, len(text))
        feedback = ""
        kinds = [kind] * (min(max(retries, 0), 2) + 1)
        if kind != "fallback" and allow_fallback:
            kinds.append("fallback")
        rejected: set[ModelKind] = set()
        attempt = 0
        for selected in kinds:
            if selected in rejected or selected != "fallback" and budget.calls >= budget.soft_limit:
                continue
            messages = base + ([HumanMessage(feedback)] if feedback else [])
            try:
                with self.attempt(
                    selected, messages, budget, run_id, node or "structured", attempt > 0
                ) as entry:
                    attempt += 1
                    output = self._invoke(
                        selected,
                        messages,
                        schema,
                        output_tokens=self.settings.analysis_output_tokens if analysis else None,
                    )
                    if not isinstance(output, schema):
                        raise OutputParserException("No object matching the response schema.")
                    entry.output_tokens_estimate = (len(output.model_dump_json().encode()) + 3) // 4
                    if validate_output is not None:
                        validate_output(output)
            except StructuredOutputRejected as exc:
                feedback = "Use the supplied options and correct these fields: " + str(exc)[:400]
            except ValidationError as exc:
                fields = [
                    ".".join(map(str, item["loc"])) for item in exc.errors(include_input=False)
                ]
                feedback = (
                    "Correct response schema validation errors in: " + ", ".join(fields)[:400]
                )
            except (
                APIResponseValidationError,
                OutputParserException,
                LengthFinishReasonError,
                ContentFilterFinishReasonError,
            ):
                feedback = "The response did not match the schema. Return one valid schema object."
            except APIConnectionError:
                feedback = "Return one valid schema object."
            except APIStatusError as exc:
                details = provider_diagnostics(exc, self.settings)
                logger.warning(
                    "OpenRouter HTTP error",
                    extra={"run_id": run_id, "node": node, "provider_error": details},
                )
                if error_type := TERMINAL_ERRORS.get(exc.status_code):
                    raise error_type(details=details) from None
                if exc.status_code < 500:
                    # Switch models for deterministic API errors.
                    rejected.add(selected)
            else:
                model_name = (
                    "FakeLLM" if self.fake is not None else self.models[selected].model_name
                )
                logger.info(
                    "Structured output validated (attempt %d, model %s)",
                    attempt,
                    model_name,
                    extra={"run_id": run_id, "node": node},
                )
                return output
        raise LLMOutputError() from None
