import json
import logging
import sys
from datetime import UTC, datetime
from urllib.parse import quote, quote_plus


class SecretRedactionFilter(logging.Filter):
    """Redact configured values in both plain text and URL query parameters."""

    def __init__(self, secrets: tuple[str, ...]) -> None:
        super().__init__()
        variants = {
            form for key in secrets if key for form in (key, quote(key, safe=""), quote_plus(key))
        }
        self.secrets = sorted(variants, key=len, reverse=True)

    def redact(self, value: str) -> str:
        for secret in self.secrets:
            value = value.replace(secret, "[REDACTED]")
        return value

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self.redact(record.getMessage())
        record.args = ()
        for name in ("run_id", "request_id", "node", "stack_info", "name"):
            value = getattr(record, name, None)
            if value is not None:
                setattr(record, name, self.redact(str(value)))
        if record.exc_info:
            record.exc_text = self.redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        elif record.exc_text:
            record.exc_text = self.redact(record.exc_text)
        return True


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "run_id": getattr(record, "run_id", None),
            "node": getattr(record, "node", None),
        }
        if request_id := getattr(record, "request_id", None):
            payload["request_id"] = request_id
        if record.exc_text:
            payload["exception"] = record.exc_text
        if record.stack_info:
            payload["stack"] = record.stack_info
        if provider_error := getattr(record, "provider_error", None):
            payload["provider_error"] = provider_error
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(redaction: SecretRedactionFilter) -> None:
    """Install one JSON handler for the backend and protect server/dependency handlers."""
    app_logger = logging.getLogger("app")
    if not app_logger.handlers:
        app_logger.addHandler(logging.StreamHandler(sys.stderr))
    app_logger.setLevel(logging.INFO)
    app_logger.propagate = False

    for name in ("app", "uvicorn", "uvicorn.access", "uvicorn.error", ""):
        for handler in logging.getLogger(name).handlers:
            for current in tuple(handler.filters):
                if isinstance(current, SecretRedactionFilter):
                    handler.removeFilter(current)
            handler.addFilter(redaction)
            if name:
                handler.setFormatter(JsonLogFormatter())
