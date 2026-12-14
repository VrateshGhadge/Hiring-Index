import asyncio
import json
from contextlib import asynccontextmanager

import httpx
import pytest

from app.config import Settings
from app.main import create_app
from app.models.brief import Brief
from app.tools.providers import ProviderPage, ProviderRouter


def settings(tmp_path, **overrides):
    return Settings(
        _env_file=None,
        data_dir=tmp_path,
        use_fake_llm=True,
        use_fixtures=True,
        fallback_provider="none",
        langsmith_tracing=False,
        **overrides,
    )


@asynccontextmanager
async def server(config, provider=None):
    application = create_app(
        config,
        provider_router=ProviderRouter(provider) if provider is not None else None,
    )
    async with application.router.lifespan_context(application):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=application),
            base_url="http://test",
        ) as client:
            yield application, client


async def start(client, text="Backend Engineer in Bangalore"):
    response = await client.post("/api/runs", json={"request_text": text})
    assert response.status_code == 202, response.text
    return "/api/runs/" + response.json()["run_id"]


def records(body):
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


async def until(client, path, status):
    async with asyncio.timeout(4):
        while True:
            response = await client.get(path)
            if status == "expired" and response.status_code == 404:
                return response.json()
            state = response.raise_for_status().json()
            if state["status"] == status:
                return state
            assert state["status"] in {"running", "needs_input"}, state
            await asyncio.sleep(0.005)


@asynccontextmanager
async def connected(application, path, cursor=0):
    """Expose ASGI chunks, since HTTPX's in-process transport buffers the entire response."""
    incoming, outgoing = asyncio.Queue(), asyncio.Queue()
    incoming.put_nowait({"type": "http.request", "body": b"", "more_body": False})
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"last-event-id", str(cursor).encode())],
    }
    task = asyncio.create_task(application(scope, incoming.get, outgoing.put))
    try:
        assert (await asyncio.wait_for(outgoing.get(), 2))["status"] == 200

        async def frame():
            message = await asyncio.wait_for(outgoing.get(), 2)
            return message.get("body", b"").decode()

        yield frame
    finally:
        incoming.put_nowait({"type": "http.disconnect"})
        await asyncio.wait_for(task, 2)


@pytest.mark.asyncio
async def test_clear_sse_exports_and_restart(tmp_path):
    config = settings(tmp_path)
    async with server(config) as (_, client):
        path = await start(client)
        response = await client.get(path + "/events")
        events = records(response.text)
        assert events[0]["type"] == "run.started"
        assert [event["seq"] for event in events] == list(range(1, len(events) + 1))
        assert len({event["run_id"] for event in events}) == 1
        assert any(event["type"] == "recap" for event in events)
        assert {event["step"] for event in events if event["type"] == "step.update"} == {
            "understand",
            "plan",
            "fetch",
            "dedupe",
            "analyse",
            "report",
        }
        progress = [event["percent"] for event in events if event["type"] == "progress"]
        assert progress == sorted(progress) and progress.count(100) == 1
        assert events[-2]["percent"] == 100 and events[-1]["type"] == "run.completed"
        assert len([event for event in events if event["type"].startswith("run.")]) == 2
        brief_id = events[-1]["brief_id"]
        assert (await client.get(path)).json()["brief_id"] == brief_id
        assert (await client.post(path + "/resume", json={})).status_code == 409
        assert (await client.post(path + "/stop")).json()["status"] == "completed"
        assert (
            records((await client.get(path + "/events", headers={"Last-Event-ID": "3"})).text)
            == events[3:]
        )
        assert (
            await client.get(path + "/events", headers={"Last-Event-ID": "99999"})
        ).status_code == 400
        brief_path = "/api/briefs/" + brief_id
        report = await client.get(brief_path)
        assert Brief.model_validate(report.json()).stats.synthetic
        for extension, media in (("json", "application/json"), ("md", "text/markdown")):
            download = await client.get(f"{brief_path}/export.{extension}")
            assert download.headers["content-type"].startswith(media)
            assert download.headers["content-disposition"].startswith("attachment;")
            if extension == "json":
                assert download.json() == report.json()
            else:
                assert "Synthetic fixture data" in download.text
        assert (await client.get("/api/briefs/invalid.id")).status_code == 404
    async with server(config) as (_, client):
        assert (await client.get(path)).json()["code"] == "run_expired"
        entries = (await client.get("/api/history?limit=1")).json()
        assert entries[0]["id"] == brief_id and entries[0]["synthetic"]
        (tmp_path / "history" / f"{brief_id}.json").write_text("broken")
        assert (await client.get("/api/history")).json() == []
        assert (await client.get(brief_path)).status_code == 200


@pytest.mark.asyncio
async def test_pause_reconnect_heartbeat_then_same_thread_resume(tmp_path):
    async with server(settings(tmp_path, sse_heartbeat_s=0.01, max_active_runs=1)) as (app, client):
        path = await start(client, "Engineer, Texas")
        paused = await until(client, path, "needs_input")
        original = app.state.run_manager.get(paused["run_id"])
        assert paused["questions"]
        async with connected(app, path + "/events") as frame:
            data = []
            while not any(event["type"] == "interrupt.clarify" for event in data):
                data.extend(records(await frame()))
            cursor = data[-1]["seq"]
            assert ": heartbeat" in await frame()
        assert (await client.get(path)).json()["status"] == "needs_input"

        async with connected(app, path + "/events", cursor - 1) as frame:
            assert records(await frame()) == data[-1:]
            answers = {q["id"]: q["options"][0]["value"] for q in paused["questions"]}
            requests = [client.post(path + "/resume", json={"answers": answers}) for _ in range(2)]
            responses = await asyncio.gather(*requests)
            assert sorted(response.status_code for response in responses) == [202, 409]
            tail = []
            while not any(event["type"] == "run.completed" for event in tail):
                tail.extend(records(await frame()))
            assert [e["seq"] for e in tail] == list(range(cursor + 1, cursor + 1 + len(tail)))
            assert all(e["run_id"] == original.id for e in tail)
            assert sum(e["type"] == "recap" for e in tail) == 1
        assert original.brief_id == original.id


class BlockingProvider:
    def __init__(self):
        self.entered = asyncio.Event()
        self.cancelled = asyncio.Event()

    async def search(self, _):
        self.entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            self.cancelled.set()


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", [True, False])
async def test_cancel_or_timeout_during_async_fetch(tmp_path, stop):
    provider = BlockingProvider()
    async with server(settings(tmp_path, run_timeout_s=1, max_active_runs=1), provider) as (
        _,
        client,
    ):
        path = await start(client)
        await asyncio.wait_for(provider.entered.wait(), 2)
        assert (await client.get("/api/health")).status_code == 200
        assert (
            await client.post("/api/runs", json={"request_text": "Designer in Bangalore"})
        ).status_code == 429
        if stop:
            assert (await client.post(path + "/stop")).json()["status"] == "cancelled"
        status = "cancelled" if stop else "failed"
        events = records((await client.get(path + "/events")).text)
        assert events[-1]["type"] == f"run.{status}"
        if not stop:
            assert events[-1]["code"] == "run_timeout" and events[-1]["recoverable"]
        assert all(event.get("percent", 0) < 100 for event in events)
        await asyncio.wait_for(provider.cancelled.wait(), 2)
        assert (await client.get("/api/history")).json() == []
        assert not list((tmp_path / "runs").glob("*/brief.*"))


@pytest.mark.asyncio
async def test_expiry_and_paused_stop_release_capacity(tmp_path):
    async with server(settings(tmp_path, pause_timeout_s=0.3, max_active_runs=1)) as (_, client):
        expired_path = await start(client, "Engineer, Texas")
        await until(client, expired_path, "needs_input")
        stopped_path = await start(client, "Engineer, Texas")
        await until(client, stopped_path, "needs_input")
        assert (await client.post(stopped_path + "/stop")).json()["status"] == "cancelled"
        assert (
            records((await client.get(stopped_path + "/events")).text)[-1]["type"]
            == "run.cancelled"
        )
        assert (await until(client, expired_path, "expired"))["code"] == "run_expired"


@pytest.mark.asyncio
async def test_clarification_wait_does_not_consume_execution_budget(tmp_path):
    async with server(settings(tmp_path, run_timeout_s=0.5, pause_timeout_s=5)) as (_, client):
        path = await start(client, "Engineer, Texas")
        await until(client, path, "needs_input")
        await asyncio.sleep(0.55)
        assert (await client.post(path + "/resume", json={"skipped": True})).status_code == 202
        assert (await until(client, path, "completed"))["percent"] == 100


@pytest.mark.asyncio
async def test_concurrent_runs_and_history_order(tmp_path):
    async with server(settings(tmp_path)) as (_, client):
        first, second = await asyncio.gather(
            start(client),
            start(client, "Data Analyst in Bangalore"),
        )
        states = await asyncio.gather(
            until(client, first, "completed"), until(client, second, "completed")
        )
        for path, state, title in zip(
            (first, second), states, ("Backend Engineer", "Data Analyst"), strict=True
        ):
            entries = records((await client.get(path + "/events")).text)
            assert entries[0]["seq"] == 1
            assert {entry["run_id"] for entry in entries} == {state["run_id"]}
            brief = (await client.get("/api/briefs/" + state["brief_id"])).json()
            assert brief["request"]["role"] == title
        assert states[0]["brief_id"] != states[1]["brief_id"]
        entries = (await client.get("/api/history")).json()
        assert [entry["created_at"] for entry in entries] == sorted(
            [entry["created_at"] for entry in entries],
            reverse=True,
        )
        assert len(entries) == 2


@pytest.mark.asyncio
async def test_insufficient_data_and_validation_errors(tmp_path):
    class EmptyProvider:
        async def search(self, query):
            return ProviderPage([], 0, query.page, False, [])

    async with server(settings(tmp_path), EmptyProvider()) as (_, client):
        bad = await client.post("/api/runs", json={"request_text": " "})
        assert bad.status_code == 422 and bad.json()["code"] == "invalid_request"
        assert bad.json()["fields"][0]["field"] == "body.request_text"
        path = await start(client)
        events = records((await client.get(path + "/events")).text)
        assert events[-1]["type"] == "run.insufficient_data"
        assert events[-1]["suggestions"]
        percents = [event["percent"] for event in events if event["type"] == "progress"]
        assert percents == sorted(percents) and max(percents) < 100
        assert any(event["type"] == "broadening" for event in events)
        headers = {
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Last-Event-ID",
        }
        assert (await client.options(path + "/events", headers=headers)).status_code == 200


@pytest.mark.asyncio
async def test_disconnect_during_fetch_does_not_stop_the_run(tmp_path):
    class GatedEmptyProvider:
        def __init__(self):
            self.entered = asyncio.Event()
            self.release = asyncio.Event()

        async def search(self, query):
            self.entered.set()
            await self.release.wait()
            return ProviderPage([], 0, query.page, False, [])

    provider = GatedEmptyProvider()
    async with server(settings(tmp_path), provider) as (application, client):
        path = await start(client)
        await asyncio.wait_for(provider.entered.wait(), 2)
        async with connected(application, path + "/events") as frame:
            assert records(await frame())[0]["type"] == "run.started"
        assert (await client.get(path)).json()["status"] == "running"
        provider.release.set()
        await until(client, path, "insufficient_data")
        events = records((await client.get(path + "/events")).text)
        assert events[-1]["type"] == "run.insufficient_data"


@pytest.mark.asyncio
async def test_deadline_during_publication_rolls_back_files(tmp_path, monkeypatch):
    from app.api.storage import BriefStore

    original = BriefStore.save

    def expired_during_save(store, brief, *, expired):
        original(store, brief, expired=lambda: True)

    monkeypatch.setattr(BriefStore, "save", expired_during_save)
    async with server(settings(tmp_path)) as (_, client):
        path = await start(client)
        events = records((await client.get(path + "/events")).text)
        assert events[-1]["type"] == "run.failed"
        assert events[-1]["code"] == "run_timeout"
        assert all(event.get("percent", 0) < 100 for event in events)
        assert (await client.get("/api/history")).json() == []
        assert not list(tmp_path.glob("runs/*/brief.*"))
        assert not list(tmp_path.glob("briefs/*.json"))
