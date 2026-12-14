import io
import json
import logging
from urllib.parse import quote_plus

from pydantic import SecretStr

from app.config import Settings
from app.logging import JsonLogFormatter, SecretRedactionFilter


def test_redacts_message_urls_context_and_exception() -> None:
    key = "test key/+"
    settings = Settings(_env_file=None, openrouter_api_key=SecretStr(key))
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(SecretRedactionFilter(settings.api_secrets()))
    handler.setFormatter(JsonLogFormatter())
    logger = logging.Logger("app.test")
    logger.addHandler(handler)

    try:
        raise ValueError(f"Provider returned {key}")
    except ValueError:
        logger.exception(
            "Request for %s with query key=%s",
            key,
            quote_plus(key),
            extra={"run_id": "run-1", "node": f"fetch {key}"},
        )

    raw = stream.getvalue()
    assert key not in raw
    assert quote_plus(key) not in raw
    entry = json.loads(raw)
    assert entry["run_id"] == "run-1"
    assert entry["node"] == "fetch [REDACTED]"
    assert entry["message"] == "Request for [REDACTED] with query key=[REDACTED]"
    assert "ValueError: Provider returned [REDACTED]" in entry["exception"]
