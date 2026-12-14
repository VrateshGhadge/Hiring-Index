import json

import httpx
import pytest
from langchain_core.messages import HumanMessage
from pydantic import SecretStr

from app.config import Settings
from app.models.domain import ParsedRequest
from app.services.llm import LLMService, get_llm


@pytest.mark.parametrize(
    ("model_name", "native"),
    [("nvidia/nemotron-3-ultra-550b-a55b:free", False), ("meta/muse-ember-1.1:free", True)],
)
def test_structured_output_uses_model_specific_wire_format(model_name, native):
    arguments = {
        "role": "Data Analyst",
        "city": "Bengaluru",
        "country_code": "IN",
        "currency": "INR" if native else "Indian rupees",
    }

    def reply(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        message = {"role": "assistant", "content": json.dumps(arguments)}
        if native:
            assert body["response_format"]["type"] == "json_schema"
            assert "tools" not in body
        else:
            assert body["tool_choice"] == "auto"
            assert "response_format" not in body
            assert "parallel_tool_calls" not in body
            function = body["tools"][0]["function"]
            assert function["name"] == "ParsedRequest"
            assert "strict" not in function
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "offline",
                        "type": "function",
                        "function": {"name": "ParsedRequest", "arguments": json.dumps(arguments)},
                    }
                ],
            }
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": message,
                        "finish_reason": "stop" if native else "tool_calls",
                    }
                ]
            },
        )

    settings = Settings(
        _env_file=None,
        use_fake_llm=False,
        openrouter_model=model_name,
        openrouter_api_key=SecretStr("offline-placeholder"),
    )
    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        service = LLMService(
            settings, factory=lambda kind: get_llm(kind, settings, http_client=client)
        )
        result = service.structured_call([HumanMessage("Offline check")], ParsedRequest, retries=0)
    assert isinstance(result, ParsedRequest)
    assert result.city == "Bengaluru"
    assert result.currency == ("INR" if native else None)
