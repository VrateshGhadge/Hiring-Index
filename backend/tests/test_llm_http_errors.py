import json
import logging

import httpx
import pytest
from langchain_core.messages import HumanMessage
from openai import APIStatusError
from pydantic import SecretStr

from app.config import Settings
from app.errors import LLMAccessError, LLMAuthenticationError, LLMRateLimited
from app.logging import JsonLogFormatter
from app.models.domain import ParsedRequest
from app.services.llm import FakeLLM, LLMService


@pytest.mark.parametrize(
    ("status", "error_type", "hint"),
    [
        (401, LLMAuthenticationError, "rejected the API credentials"),
        (403, LLMAccessError, "denied access"),
        (429, LLMRateLimited, "rate-limited"),
    ],
)
def test_terminal_model_error_logs_only_sanitized_diagnostics(status, error_type, hint, caplog):
    key = "fixture key/123456"
    request = httpx.Request(
        "POST",
        "https://openrouter.ai/api/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}", "X-Private-Header": "private-request-value"},
    )
    response = httpx.Response(
        status,
        request=request,
        headers={
            "X-Request-ID": "request-123",
            "Retry-After": "15",
            "Set-Cookie": "private-cookie",
        },
    )
    upstream = f"Request rejected for {key}; Authorization: Bearer another-private-token"
    error = APIStatusError(
        "raw exception text should never be logged",
        response=response,
        body={
            "error": {
                "message": upstream,
                "metadata": {
                    "provider_name": "Example provider",
                    "raw": "private-provider-payload",
                },
            }
        },
    )
    settings = Settings(_env_file=None, openrouter_api_key=SecretStr(key))
    fake = FakeLLM([error])
    service = LLMService(settings, fake=fake)
    with caplog.at_level(logging.WARNING, logger="app.services.llm"):
        with pytest.raises(error_type, match=hint) as raised:
            service.structured_call([HumanMessage("Private prompt")], ParsedRequest, run_id="run-1")

    assert len(fake.calls) == 1
    assert raised.value.status_code == status
    line = JsonLogFormatter().format(caplog.records[-1])
    assert json.loads(line)["provider_error"] == {
        "http_status": status,
        "upstream_message": "Request rejected for [REDACTED]; [REDACTED]",
        "provider": "Example provider",
        "request_id": "request-123",
        "retry_after": "15",
    }
    for private in (
        key,
        "another-private-token",
        "private-request-value",
        "private-cookie",
        "private-provider-payload",
        "Private prompt",
        "raw exception text",
    ):
        assert private not in line
    assert key not in str(raised.value)


def test_error_without_optional_metadata(caplog):
    response = httpx.Response(429, request=httpx.Request("POST", "https://openrouter.ai"))
    error = APIStatusError("rate limited", response=response, body=None)
    service = LLMService(Settings(_env_file=None), fake=FakeLLM([error]))
    with pytest.raises(LLMRateLimited):
        service.structured_call([HumanMessage("Nurse")], ParsedRequest)
    assert caplog.records[-1].provider_error == {"http_status": 429}
