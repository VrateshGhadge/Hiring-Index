from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import Settings
from .errors import ScoutError
from .logging import SecretRedactionFilter, configure_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings()
    redaction = SecretRedactionFilter(settings.api_secrets())

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        configure_logging(redaction)
        yield

    app = FastAPI(title="Talent Market Scout", lifespan=lifespan)
    app.state.settings = settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Last-Event-ID"],
    )

    @app.exception_handler(ScoutError)
    async def handle_scout_error(_: Request, error: ScoutError) -> JSONResponse:
        return JSONResponse(
            status_code=error.status_code,
            content={
                "code": redaction.redact(error.code),
                "message": redaction.redact(error.user_message),
                "recoverable": error.recoverable,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def handle_invalid_request(_: Request, __: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            content={
                "code": "invalid_request",
                "message": "Check the submitted values and try again.",
                "recoverable": False,
            },
        )

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
