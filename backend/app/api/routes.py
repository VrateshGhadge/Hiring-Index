from typing import Annotated

from fastapi import APIRouter, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, StringConstraints

from app.errors import ScoutError
from app.models.brief import Brief
from app.models.domain import ClarifyAnswers
from app.services.render import brief_to_json, brief_to_markdown

from .runs import RunManager
from .storage import HistoryEntry

router = APIRouter(prefix="/api")


class StartRun(BaseModel):
    request_text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]


class RunStartedResponse(BaseModel):
    run_id: str


class BriefUnavailable(ScoutError):
    status_code = 404
    code = "brief_not_found"
    user_message = "The market brief could not be found."


def manager(request: Request) -> RunManager:
    return request.app.state.run_manager


@router.post("/runs", status_code=202)
async def start(request: Request, body: StartRun) -> RunStartedResponse:
    return RunStartedResponse(run_id=manager(request).start(body.request_text).id)


@router.get("/runs/{run_id}")
async def snapshot(request: Request, run_id: str) -> dict:
    return manager(request).get(run_id).snapshot()


@router.get("/runs/{run_id}/events")
async def events(
    request: Request,
    run_id: str,
    last_event_id: Annotated[int, Header(alias="Last-Event-ID", ge=0, le=2**63 - 1)] = 0,
) -> StreamingResponse:
    runs = manager(request)
    run = runs.get(run_id)
    if last_event_id > len(run.events):
        raise InvalidCursor()
    return StreamingResponse(
        run.stream(last_event_id, runs.settings.sse_heartbeat_s),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class InvalidCursor(ScoutError):
    status_code = 400
    code = "invalid_event_id"
    user_message = "Last-Event-ID is ahead of this run’s event stream."


@router.post("/runs/{run_id}/resume", status_code=202)
async def resume(request: Request, run_id: str, answers: ClarifyAnswers) -> dict:
    runs = manager(request)
    run = runs.get(run_id)
    runs.resume(run, answers)
    return {"run_id": run.id, "status": run.status}


@router.post("/runs/{run_id}/stop")
async def stop(request: Request, run_id: str) -> dict:
    runs = manager(request)
    run = runs.get(run_id)
    runs.stop(run)
    return {"run_id": run.id, "status": run.status}


@router.get("/briefs/{brief_id}")
def get_brief(request: Request, brief_id: str) -> Brief:
    brief = manager(request).store.load(brief_id)
    if brief is None:
        raise BriefUnavailable()
    return brief


@router.get("/briefs/{brief_id}/export.json")
def download_json(request: Request, brief_id: str) -> Response:
    brief = get_brief(request, brief_id)
    return Response(
        brief_to_json(brief),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{brief_id}.json"'},
    )


@router.get("/briefs/{brief_id}/export.md")
def download_markdown(request: Request, brief_id: str) -> Response:
    brief = get_brief(request, brief_id)
    return Response(
        brief_to_markdown(brief),
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{brief_id}.md"'},
    )


@router.get("/history")
def history(
    request: Request, limit: Annotated[int, Query(ge=1, le=100)] = 10
) -> list[HistoryEntry]:
    return manager(request).store.history(limit)
