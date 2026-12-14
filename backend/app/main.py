import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from http import HTTPStatus
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api.routes import router
from .api.runs import RunManager
from .config import Settings
from .errors import ScoutError
from .logging import SecretRedactionFilter, configure_logging
from .tools.providers import ProviderRouter


def create_app(
    settings: Settings | None = None, *, provider_router: ProviderRouter | None = None
) -> FastAPI:
    settings = settings if settings is not None else Settings()
    redaction = SecretRedactionFilter(settings.api_secrets())

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        configure_logging(redaction)
        runs = RunManager(settings, router=provider_router)
        application.state.run_manager = runs
        try:
            yield
        finally:
            await runs.close()

    app = FastAPI(title="Talent Market Scout", lifespan=lifespan)
    app.state.settings = settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Last-Event-ID"],
        expose_headers=["Content-Disposition", "X-Request-ID"],
    )

    @app.middleware("http")
    async def request_id(request: Request, call_next):
        identifier = uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = identifier
        logging.getLogger("app.api").info(
            "%s %s responded %s",
            request.method,
            request.scope["route"].path if request.scope.get("route") else "(unmatched)",
            response.status_code,
            extra={"request_id": identifier},
        )
        return response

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
    async def handle_invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            content={
                "code": "invalid_request",
                "message": "Check the submitted values and try again.",
                "recoverable": False,
                "fields": [
                    {"field": ".".join(map(str, row["loc"])), "message": "Invalid value."}
                    for row in error.errors()
                ],
            },
        )

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(router)
    return app


app = create_app()
