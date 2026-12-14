"""Run 20 reproducible fault combinations with FakeLLM and offline fixture providers."""

import argparse
import asyncio
import os
import random
from pathlib import Path
from tempfile import TemporaryDirectory

from langchain_core.exceptions import OutputParserException

from app.agent.prompts.analysis import BatchExtraction
from app.agent.prompts.brief import BriefNarrative
from app.api.runs import TERMINAL, RunManager
from app.config import Settings
from app.errors import ProviderBudgetExhausted, ProviderRateLimited, ProviderTimeout
from app.models.domain import ClarifyAnswers
from app.services.llm import FakeLLM, LLMService
from app.tools.adzuna import AdzunaClient
from app.tools.providers import ProviderRouter

SCENARIOS = ("partial", "429", "timeout", "models", "budget", "cancel", "clarify")


class FaultProvider:
    def __init__(self, config, scenario):
        self.fixture = AdzunaClient(config, None, market_fixtures=True)
        self.scenario = scenario
        self.calls = 0

    async def search(self, query):
        self.calls += 1
        if self.scenario == "partial" and self.calls > 1:
            raise ProviderBudgetExhausted()
        if self.scenario == "429":
            raise ProviderRateLimited()
        if self.scenario == "timeout":
            raise ProviderTimeout()
        return await self.fixture.search(query)


class FaultLLM(FakeLLM):
    def __init__(self, broken):
        super().__init__()
        self.broken = broken

    def invoke(self, kind, messages, schema):
        result = super().invoke(kind, messages, schema)
        if self.broken and schema in (BatchExtraction, BriefNarrative):
            raise OutputParserException("Seeded validation failure.")
        return result


async def run_case(seed: int, root: Path) -> str:
    rng = random.Random(seed)
    scenario = SCENARIOS[seed % len(SCENARIOS)]
    config = Settings(
        _env_file=None,
        data_dir=root / str(seed),
        use_fixtures=True,
        use_fake_llm=True,
        fallback_provider="none",
        langsmith_tracing=False,
        llm_request_budget=7 if scenario == "budget" else 12,
        batch_size=16 if scenario == "budget" else rng.choice([25, 32, 50]),
    )
    provider = FaultProvider(config, scenario)
    llm = LLMService(config, fake=FaultLLM(scenario == "models"))
    manager = RunManager(config, router=ProviderRouter(provider), llm=llm)
    text = (
        "Engineer, Texas"
        if scenario == "clarify"
        else rng.choice(
            ["Backend Engineer, Bangalore", "Data Analyst, Bangalore", "Nurse, Berlin"],
        )
    )
    try:
        async with asyncio.timeout(10):
            run = manager.start(text)
            if scenario == "cancel":
                manager.stop(run)
            while run.status not in TERMINAL:
                if run.status == "needs_input":
                    assert scenario == "clarify"
                    manager.resume(run, ClarifyAnswers(skipped=True))
                else:
                    await run.changed.wait()
            expected = {
                "cancel": "cancelled",
                "429": "failed",
                "timeout": "failed",
            }.get(scenario, "completed")
            assert run.status == expected, f"{scenario}: {run.status} instead of {expected}"
            assert len(llm.metrics(run.id)) <= config.llm_request_budget
            assert len([e for e in run.events if e.type in {f"run.{s}" for s in TERMINAL}]) == 1
            progress = [e.percent for e in run.events if e.type == "progress"]
            assert progress == sorted(progress)
            if expected == "completed":
                brief = manager.store.load(run.brief_id)
                assert brief and brief.stats.synthetic and brief.stats.demand.postings_n
                if scenario == "models":
                    assert brief.run_notes.narrative_fallback
                if scenario == "budget":
                    assert any("budget" in note for note in brief.run_notes.assumptions)
                if scenario == "partial":
                    assert any("budget" in note for note in brief.run_notes.assumptions)
                if scenario == "clarify":
                    assert brief.run_notes.questions and brief.run_notes.answers.skipped
            else:
                assert manager.store.load(run.id) is None
                assert 100 not in progress
            assert not getattr(provider.fixture, "http_attempts", {})
            return f"{scenario}: {run.status} ({len(llm.metrics(run.id))} model attempts)"
    finally:
        await manager.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, help="Run one seed instead of the default 20.")
    args = parser.parse_args()
    seeds = range(20) if args.seed is None else [args.seed]
    os.environ["LANGSMITH_TRACING"] = "false"
    failed = []
    with TemporaryDirectory(prefix="scout-chaos-") as temp:
        for seed in seeds:
            try:
                print(f"seed {seed}: {asyncio.run(run_case(seed, Path(temp)))}")
            except Exception as error:
                failed.append(seed)
                print(f"seed {seed}: FAIL ({type(error).__name__}): {error}")
    if failed:
        raise SystemExit(f"Failing seeds: {failed}")


if __name__ == "__main__":
    main()
