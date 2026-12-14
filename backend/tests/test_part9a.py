import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock

import httpx
import pytest
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import SecretStr
from test_api import connected, server, start, until
from test_search_graph import FixtureMarket, jobs, runner

from app.agent.graph import IntakeRunner, analyse_postings
from app.config import Settings
from app.errors import LLMOutputError
from app.models.domain import ClarifyAnswers, JobPosting, ParsedRequest
from app.services.llm import CallBudget, FakeLLM, LLMService, retry_after_seconds
from app.services.salary import assess_salary


def config(tmp_path, **extra):
    return Settings(
        _env_file=None,
        data_dir=tmp_path,
        use_fixtures=True,
        use_fake_llm=True,
        fallback_provider="none",
        langsmith_tracing=False,
        **extra,
    )


@pytest.mark.parametrize(
    "text",
    [
        "Junior Backend Engineer, Bangalore",
        "I want to hire a junior backend engineer in Bangalore",
        "i want to to hire a backend engineer in banglore, junior role",
        "  JUNIOR   BACKEND ENGINEER,    BANGALORE  ",
    ],
)
def test_junior_intake_normalizes_role_location_and_seniority(tmp_path, text):
    state = IntakeRunner(config(tmp_path), intake_only=True).start("junior", text)
    parsed = state["parsed"]
    assert (parsed.role, parsed.city, parsed.country_code, parsed.seniority) == (
        "Backend Engineer",
        "Bengaluru",
        "IN",
        "entry",
    )
    assert (parsed.currency, parsed.work_mode) == ("INR", "any")
    assert not state.get("__interrupt__")


def test_berlin_currency_and_work_mode(tmp_path):
    state = IntakeRunner(config(tmp_path), intake_only=True).start(
        "berlin",
        "Senior Data Scientist, Berlin, remote, EUR",
    )
    parsed = state["parsed"]
    assert (parsed.role, parsed.city, parsed.seniority, parsed.work_mode, parsed.currency) == (
        "Data Scientist",
        "Berlin",
        "senior",
        "remote",
        "EUR",
    )


@pytest.mark.parametrize("text", ["🧪", "Bangalore", "Engineer, Springfield"])
def test_missing_or_ambiguous_intake_resumes_once(tmp_path, text):
    workflow = IntakeRunner(config(tmp_path), intake_only=True)
    initial = workflow.start("pause", text)
    assert initial.get("__interrupt__") and initial["status"] == "needs_input"
    result = workflow.resume("pause", ClarifyAnswers(skipped=True))
    assert not result.get("__interrupt__") and result["clarify_rounds"] == 1


@pytest.mark.parametrize("volume", [0, 3, 40, 100, 200, 250, 300, 500, 600])
def test_analysis_volume_matrix_preserves_full_input(tmp_path, volume):
    settings = config(tmp_path)
    service = LLMService(settings)
    rows = [
        JobPosting(id=str(i), source="test:fixture", title="Data Analyst", description="Use SQL.")
        for i in range(volume)
    ]
    result = analyse_postings(settings, service, "volume", ParsedRequest(role="Data Analyst"), rows)
    assert result["stats"].demand.postings_n == volume
    assert len(result["features_by_id"]) == volume
    assert result["llm_calls"] <= settings.llm_request_budget - 2
    if volume == 0:
        assert result["status"] == "insufficient_data"
    if volume > 200:
        assert len(result["batch_notes"]) > 1


@pytest.mark.parametrize("size", [16, 25, 32, 50])
def test_300_posting_batch_profiles(tmp_path, size):
    settings = config(tmp_path, batch_size=size)
    service = LLMService(settings)
    state = IntakeRunner(settings, service).start("profile", "Data Analyst, Bangalore")
    assert state["status"] == "completed"
    assert state["stats"].demand.postings_n == 300
    assert state["llm_calls"] == len(service.metrics("profile")) <= 12
    assert len(state["batch_notes"]) == -(-300 // size)
    if size == 50:
        assert all(not batch["fallback"] for batch in state["batch_notes"])
        assert state["llm_calls"] == 10
    if size in {16, 25, 32}:
        assert any(batch["fallback"] == "model budget exhausted" for batch in state["batch_notes"])


def test_production_500_posting_cap(tmp_path):
    provider = FixtureMarket(lambda _: jobs(600))
    workflow = runner(provider, target_postings=600, max_fetch_tool_calls=20, data_dir=tmp_path)
    state = workflow.start("fetch-cap", "Backend Engineer, Bangalore")
    assert state["status"] == "completed"
    assert state["fetched_count"] == state["stats"].demand.postings_n == 500
    assert [query.page for query in provider.calls] == list(range(1, 11))


def test_concurrent_attempts_share_run_budget_and_leave_narrative_reserve(tmp_path):
    service = LLMService(config(tmp_path, llm_request_budget=7, llm_provider_concurrency=3))
    prompt = [SystemMessage("Parse the input."), HumanMessage("Data Analyst, Bangalore")]

    def call(_):
        try:
            service.structured_call(
                prompt,
                ParsedRequest,
                budget=CallBudget(),
                run_id="same",
                node="analyse_batch",
            )
            return True
        except LLMOutputError as error:
            assert error.code == "llm_budget_exhausted"
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(call, range(20))) == 5
    for _ in range(2):
        service.structured_call(prompt, ParsedRequest, run_id="same", node="write_brief")
    assert len(service.metrics("same")) == 7
    assert service.metrics("another") == []


@pytest.mark.parametrize("retry_after", [None, "10"])
def test_shared_429_cooldown_prevents_followup_provider_attempts(tmp_path, retry_after):
    from openai import RateLimitError

    class Limited(FakeLLM):
        def invoke(self, kind, messages, schema):
            request = httpx.Request("POST", "https://example.invalid")
            headers = {"Retry-After": retry_after} if retry_after else {}
            raise RateLimitError(
                "Mock rate limit",
                response=httpx.Response(429, headers=headers, request=request),
                body={},
            )

    service = LLMService(config(tmp_path), fake=Limited())
    for run_id in ("first", "sibling"):
        with pytest.raises(LLMOutputError):
            service.structured_call([HumanMessage("request")], ParsedRequest, run_id=run_id)
    assert service.metrics("first")[0]["status"] == "failed"
    assert service.metrics("sibling") == []
    assert retry_after_seconds(retry_after) == (10 if retry_after else 0)


def test_explicit_high_salary_retained_and_predicted_sample_excluded(tmp_path):
    posting = JobPosting(
        id="1",
        source="test:fixture",
        title="Engineer",
        salary_currency="USD",
        salary_min=1_200_000,
        description="1,200,000 per year.",
    )
    salary = assess_salary(posting)
    assert salary.salary.annual_mid == 1_200_000
    assert "high_salary_with_explicit_period" in salary.flags
    settings = config(tmp_path)
    predicted = [
        posting.model_copy(update={"id": str(i), "salary_is_predicted": True}) for i in range(20)
    ]
    result = analyse_postings(
        settings,
        LLMService(settings),
        "predicted",
        ParsedRequest(currency="USD"),
        predicted,
    )
    pay = result["stats"].compensation
    assert pay.predicted_n == 20 and pay.disclosed_n == pay.usable_n == 0
    assert pay.median is None and pay.histogram is None


@pytest.mark.asyncio
async def test_cancellation_during_parallel_analysis_blocks_late_publication(tmp_path, monkeypatch):
    from app.agent.nodes import analysis

    entered = Event()
    parallel = Event()
    lock = Lock()
    running = 0
    release = Event()
    original = analysis.analyse_batch

    def block(*args, **kwargs):
        nonlocal running
        with lock:
            running += 1
            entered.set()
            if running >= 2:
                parallel.set()
        try:
            assert release.wait(5)
            return original(*args, **kwargs)
        finally:
            with lock:
                running -= 1

    monkeypatch.setattr("app.agent.graph.analyse_batch", block)
    async with server(config(tmp_path)) as (app, client):
        path = await start(client, "Data Analyst, Bangalore")
        try:
            assert await asyncio.to_thread(parallel.wait, 3) and entered.is_set()
            assert (await client.post(path + "/stop")).json()["status"] == "cancelled"
        finally:
            release.set()
        await until(client, path, "cancelled")
        assert (await client.get("/api/history")).json() == []
        assert not list(tmp_path.glob("runs/*/brief.*"))
        run_id = path.rsplit("/", 1)[-1]
        assert all(
            row["node"] != "analyse_batch" for row in app.state.run_manager.llm.metrics(run_id)
        )


@pytest.mark.asyncio
async def test_configured_secrets_are_not_echoed_and_cors_paths_are_restricted(tmp_path):
    secret = "offline-synthetic-secret-9a"
    async with server(config(tmp_path, openrouter_api_key=SecretStr(secret))) as (app, client):
        path = await start(client, f"Nurse, {secret}")
        await until(client, path, "needs_input")
        async with connected(app, path + "/events") as frame:
            sse = ""
            async with asyncio.timeout(2):
                while '"type":"interrupt.clarify"' not in sse:
                    sse += await frame()
        assert secret not in sse and "[REDACTED]" in sse
        assert secret not in (await client.get(path)).text
        invalid = await client.post("/api/runs", json={"request_text": "x" * 1001})
        assert invalid.status_code == 422
        unknown = await client.get("/api/briefs/not-a-valid-id/export.json")
        assert unknown.status_code == 404
        preflight = await client.options(
            path + "/events",
            headers={
                "Origin": "https://example.invalid",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert "access-control-allow-origin" not in preflight.headers
        await client.post(path + "/stop")
        run_id = path.rsplit("/", 1)[-1]
        metrics_file = tmp_path / "runs" / run_id / "metrics.json"
        async with asyncio.timeout(2):
            while not metrics_file.exists():
                await asyncio.sleep(0.01)
        metrics = json.loads(metrics_file.read_text())
        assert metrics["simulated_llm"] and metrics["adzuna_http_attempts"] == 0
