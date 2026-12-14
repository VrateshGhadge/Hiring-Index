from http import HTTPStatus


class ScoutError(Exception):
    """An application error with a public message and optional private diagnostic details."""

    code = "scout_error"
    user_message = "Something went wrong. Please try again."
    recoverable = False
    status_code = HTTPStatus.INTERNAL_SERVER_ERROR

    def __init__(
        self,
        code: str | None = None,
        user_message: str | None = None,
        recoverable: bool | None = None,
        details: dict[str, object] | None = None,
    ) -> None:
        self.code = type(self).code if code is None else code
        self.user_message = type(self).user_message if user_message is None else user_message
        self.recoverable = type(self).recoverable if recoverable is None else recoverable
        self.details = {} if details is None else details.copy()
        super().__init__(self.user_message)


class ConfigError(ScoutError):
    code = "config_error"
    user_message = "A required service setting is missing. Check the backend configuration."
    status_code = HTTPStatus.SERVICE_UNAVAILABLE


class ProviderRateLimited(ScoutError):
    code = "provider_rate_limited"
    user_message = "The jobs provider is busy. Please try again shortly."
    recoverable = True
    status_code = HTTPStatus.TOO_MANY_REQUESTS


class ProviderTimeout(ScoutError):
    code = "provider_timeout"
    user_message = "The jobs provider took too long to respond."
    recoverable = True
    status_code = HTTPStatus.GATEWAY_TIMEOUT


class ProviderError(ScoutError):
    code = "provider_error"
    user_message = "The jobs provider could not complete the request."
    recoverable = True
    status_code = HTTPStatus.BAD_GATEWAY


class ProviderBudgetExhausted(ProviderError):
    code = "provider_budget_exhausted"
    user_message = "The approved Adzuna HTTP request budget is exhausted."
    # No automatic retry can restore an authorization budget.
    recoverable = False


class UnsupportedLocation(ScoutError):
    code = "unsupported_location"
    user_message = "The jobs provider does not cover that location. Try another location."
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY


class LLMOutputError(ScoutError):
    code = "llm_output_error"
    user_message = "The research model returned an incomplete response."
    recoverable = True
    status_code = HTTPStatus.BAD_GATEWAY


class LLMAuthenticationError(LLMOutputError):
    code = "llm_authentication_error"
    user_message = "OpenRouter rejected the API credentials. Check OPENROUTER_API_KEY."
    recoverable = False
    status_code = HTTPStatus.UNAUTHORIZED


class LLMAccessError(LLMOutputError):
    code = "llm_access_error"
    user_message = "OpenRouter denied access to the configured model. Check model access settings."
    recoverable = False
    status_code = HTTPStatus.FORBIDDEN


class LLMRateLimited(LLMOutputError):
    code = "llm_rate_limited"
    user_message = "OpenRouter rate-limited the request. Wait before retrying or use offline mode."
    status_code = HTTPStatus.TOO_MANY_REQUESTS


class InsufficientData(ScoutError):
    code = "insufficient_data"
    user_message = "There are too few relevant postings for a reliable brief."
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY


class RunCancelled(ScoutError):
    code = "run_cancelled"
    user_message = "This research run was cancelled."
    status_code = HTTPStatus.CONFLICT
