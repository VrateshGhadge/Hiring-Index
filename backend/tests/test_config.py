from pathlib import Path

import pytest

from app.config import REPO_ROOT, Settings
from app.errors import ConfigError


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for field in Settings.model_fields:
        monkeypatch.delenv(field.upper(), raising=False)


def test_load_without_credentials(clean_env: None) -> None:
    settings = Settings(_env_file=None)

    assert settings.min_relevant_postings == 100
    assert settings.data_dir == REPO_ROOT / "backend/data"
    assert settings.cors_origins == ["http://localhost:5173"]
    assert settings.api_secrets() == ()
    with pytest.raises(ConfigError, match="ADZUNA_APP_ID"):
        settings.require_adzuna_credentials()
    with pytest.raises(ConfigError, match="OPENROUTER_API_KEY"):
        settings.require_openrouter_key()


def test_dotenv_and_overrides(
    tmp_path: Path, clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "USE_FIXTURES=1\n"
        "CORS_ORIGINS=http://localhost:5173, http://127.0.0.1:5173\n"
        "DATA_DIR=custom/data\n"
        "ADZUNA_APP_ID=fixture-app-id\n"
        "ADZUNA_APP_KEY=fixture-key\n"
        "OPENROUTER_API_KEY=fixture-model-key\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("MIN_RELEVANT_POSTINGS", "25")

    settings = Settings(_env_file=env_file)

    assert settings.use_fixtures
    assert settings.data_dir == REPO_ROOT / "custom/data"
    assert settings.cors_origins == ["http://localhost:5173", "http://127.0.0.1:5173"]
    assert settings.min_relevant_postings == 25
    assert settings.require_adzuna_credentials() == ("fixture-app-id", "fixture-key")
    assert settings.require_openrouter_key() == "fixture-model-key"
    assert "fixture-key" not in str(settings)


def test_example_documents_every_environment_variable() -> None:
    example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    keys = {line.partition("=")[0] for line in example.splitlines() if "=" in line}
    assert keys == {name.upper() for name in Settings.model_fields}
