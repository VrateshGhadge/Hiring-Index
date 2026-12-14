from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.errors import ProviderRateLimited, ScoutError
from app.main import create_app


def test_health_and_cors() -> None:
    app = create_app(Settings(_env_file=None, cors_origins=["http://localhost:5173"]))
    with TestClient(app) as client:
        result = client.get("/api/health", headers={"Origin": "http://localhost:5173"})

    assert result.status_code == 200
    assert result.json() == {"status": "ok"}
    assert result.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_scout_error_is_public_and_redacted() -> None:
    settings = Settings(_env_file=None, openrouter_api_key=SecretStr("test-secret"))
    app = create_app(settings)

    @app.get("/test-error")
    def fail() -> None:
        raise ProviderRateLimited(
            user_message="Retry after test-secret.",
            details={"provider_response": "internal message"},
        )

    with TestClient(app) as client:
        result = client.get("/test-error")

    assert result.status_code == 429
    assert result.json() == {
        "code": "provider_rate_limited",
        "message": "Retry after [REDACTED].",
        "recoverable": True,
    }


def test_base_error_preserves_explicit_values() -> None:
    error = ScoutError("custom", "Safe message", False, {"internal": "private"})
    assert error.code == "custom"
    assert error.user_message == "Safe message"
    assert error.recoverable is False
    assert error.details == {"internal": "private"}
    assert str(error) == "Safe message"
