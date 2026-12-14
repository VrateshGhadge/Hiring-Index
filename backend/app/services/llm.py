import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from threading import Lock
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
        http_client=http_client,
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

    def _model(self, kind: ModelKind) -> ChatOpenAI:
        with self.model_lock:
            if kind not in self.models:
                self.models[kind] = self.factory(kind)
            return self.models[kind]

    def _invoke(self, kind: ModelKind, messages: list[BaseMessage], schema: type[Schema]) -> Schema:
        if self.fake is not None:
            return self.fake.invoke(kind, messages, schema)
        model = self._model(kind)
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
        budget.take(fallback=False)
        if self.fake is not None:
            return next(self.fake.tool_responses, AIMessage(content=""))
        model = self._model("main")
        try:
            with tracing_context(enabled=False):
                return model.bind_tools([search_tool], tool_choice="auto").invoke(messages)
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
        remaining = MAX_INPUT_CHARS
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
            budget.take(fallback=selected == "fallback")
            attempt += 1
            messages = base + ([HumanMessage(feedback)] if feedback else [])
            try:
                output = self._invoke(selected, messages, schema)
                if not isinstance(output, schema):
                    raise OutputParserException("No object matching the response schema.")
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
