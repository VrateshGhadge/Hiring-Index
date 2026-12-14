from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from .errors import ConfigError

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    adzuna_app_id: SecretStr = Field(default=SecretStr(""), description="Adzuna application ID.")
    adzuna_app_key: SecretStr = Field(default=SecretStr(""), description="Adzuna application key.")
    openrouter_api_key: SecretStr = Field(default=SecretStr(""), description="OpenRouter API key.")
    openrouter_model: str = Field(default="meta/muse-ember-1.1:free", description="Main model ID.")
    openrouter_fast_model: str = Field(
        default="meta/muse-ember-1.1:free", description="Low-cost model ID for batch extraction."
    )
    openrouter_fallback_model: str = Field(
        default="openrouter/free", description="Fallback model ID for recoverable model errors."
    )
    langsmith_tracing: bool = Field(default=False, description="Enable optional LangSmith tracing.")
    langsmith_api_key: SecretStr = Field(default=SecretStr(""), description="LangSmith API key.")
    min_relevant_postings: int = Field(default=100, ge=1, description="Minimum useful sample size.")
    max_broaden_retries: int = Field(default=2, ge=0, le=2, description="Extra broadened searches.")
    target_postings: int = Field(default=300, ge=1, description="Desired number of postings.")
    max_postings_fetch: int = Field(default=500, ge=1, description="Maximum postings to fetch.")
    llm_request_budget: int = Field(default=12, ge=7, description="Hard model attempts per run.")
    llm_provider_concurrency: int = Field(default=2, ge=1, description="Concurrent model requests.")
    analysis_input_bytes: int = Field(
        default=28_000, ge=1000, description="Analysis prompt byte cap."
    )
    analysis_output_tokens: int = Field(
        default=7500, ge=150, description="Analysis response token cap."
    )
    adzuna_http_budget: int = Field(
        default=0, ge=0, description="Approved requests per live provider instance."
    )
    batch_size: int = Field(default=50, ge=1, description="Maximum postings per analysis batch.")
    batch_concurrency: int = Field(default=4, ge=1, description="Concurrent analysis batches.")
    max_clarify_questions: int = Field(default=3, ge=1, le=3, description="Questions per pause.")
    max_clarify_rounds: int = Field(
        default=1, ge=1, le=1, description="Required clarification rounds."
    )
    http_timeout_s: float = Field(
        default=15, gt=0, description="Provider request timeout in seconds."
    )
    posting_description_max_chars: int = Field(default=500, ge=1, description="Posting text cap.")
    max_fetch_tool_calls: int = Field(default=8, ge=1, description="Job tool call budget.")
    must_have_skill_share: float = Field(default=0.4, ge=0, le=1, description="Core skill share.")
    nice_to_have_skill_share: float = Field(
        default=0.15, ge=0, le=1, description="Optional skill share."
    )
    max_active_runs: int = Field(default=5, ge=1, description="Concurrent research executions.")
    run_timeout_s: float = Field(default=300, gt=0, description="Active execution budget per run.")
    pause_timeout_s: float = Field(
        default=1800, gt=0, description="Clarification expiry in seconds."
    )
    sse_heartbeat_s: float = Field(default=15, gt=0, description="SSE heartbeat interval.")
    use_fake_llm: bool = Field(default=False, description="Use the deterministic offline model.")
    use_fixtures: bool = Field(default=True, description="Use offline job fixtures.")
    data_dir: Path = Field(default=Path("backend/data"), description="Runtime JSON directory.")
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173"],
        description="Comma-separated origins allowed to call the backend.",
    )
    fallback_provider: Literal["none", "treg"] = Field(
        default="none", description="Optional fallback jobs provider."
    )
    treg_api_key: SecretStr = Field(default=SecretStr(""), description="Optional Treg API key.")
    fallback_max_results: int = Field(default=100, ge=1, description="Fallback posting cap.")

    @field_validator("data_dir")
    @classmethod
    def resolve_data_dir(cls, value: Path) -> Path:
        return REPO_ROOT / value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @model_validator(mode="after")
    def check_skill_thresholds(self):
        if self.nice_to_have_skill_share > self.must_have_skill_share:
            raise ValueError("Optional skill threshold must not exceed the core skill threshold.")
        return self

    def require_adzuna_credentials(self) -> tuple[str, str]:
        app_id = self.adzuna_app_id.get_secret_value().strip()
        app_key = self.adzuna_app_key.get_secret_value().strip()
        if not app_id or not app_key:
            raise ConfigError(
                user_message="Set ADZUNA_APP_ID and ADZUNA_APP_KEY to search live jobs."
            )
        return app_id, app_key

    def require_openrouter_key(self) -> str:
        key = self.openrouter_api_key.get_secret_value().strip()
        if not key:
            raise ConfigError(user_message="Set OPENROUTER_API_KEY to use the live research model.")
        return key

    def api_secrets(self) -> tuple[str, ...]:
        fields = (
            self.adzuna_app_id,
            self.adzuna_app_key,
            self.openrouter_api_key,
            self.langsmith_api_key,
            self.treg_api_key,
        )
        return tuple(value for field in fields if (value := field.get_secret_value().strip()))
