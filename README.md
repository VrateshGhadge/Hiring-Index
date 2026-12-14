# Talent Market Scout

Talent Market Scout turns a role and location into an evidence-linked hiring market brief. The offline walkthrough uses labeled synthetic postings.

## Backend setup

Install Python 3.11 or newer, [uv](https://docs.astral.sh/uv/), and Make. From the repository root:

```sh
make install
make dev
curl -fsS http://localhost:8000/api/health
```

The health endpoint returns `{"status":"ok"}` and starts with blank credentials. Copy `.env.example` to `.env` when overriding settings. Leave credentials blank for offline development.

```sh
make test
make lint
uv run --directory backend python -m app.scripts.export_schemas
```

## Try the jobs data layer

```sh
uv run --directory backend python -m app.scripts.try_search "Data Analyst" "Bangalore" in
```

The command defaults to synthetic fixtures even when local credentials exist. The summary labels those results as fixture data. See [design notes](docs/DESIGN_NOTES.md) for the live verification quota, salary assumptions, and deferred fallback integration.

## Generate an offline market brief

```sh
export USE_FIXTURES=1 USE_FAKE_LLM=1 FALLBACK_PROVIDER=none LANGSMITH_TRACING=false
uv run --locked --directory backend python -m app.cli "Backend Engineer, Bangalore" --fake-llm
uv run --locked --directory backend python -m app.cli "Engineer, Texas" --fake-llm
```

The ambiguous request pauses for clarification and resumes on the same thread. A completed run prints the paths to `brief.json` and `brief.md`. Both files and the supporting `postings.json` and `evidence.json` live in `DATA_DIR/runs/<run_id>/`. The default `DATA_DIR` is `backend/data`.

## Confidence and hiring outlook

Confidence starts at High for findings with at least 50 observations, Medium at 20–49, and Low below 20. Larger samples give individual postings less influence. Close category or skill shares can still make a finding less clear. Those findings drop one level. Compensation uses only usable normalized salary observations for its confidence.

The outlook is a directional proxy for observed posting demand. It uses posting volume, employer concentration, recency and pay dispersion. Actual candidate supply, applicant volume, hiring outcomes and time-to-fill are unknown. The CLI and browser can produce synthetic reports for review.

See the [design notes](docs/DESIGN_NOTES.md) for the scoring thresholds, recommendation rules and limitations.

## Run the research API with fixtures

```sh
USE_FIXTURES=1 USE_FAKE_LLM=1 FALLBACK_PROVIDER=none LANGSMITH_TRACING=false make dev
```

In a second shell:

```sh
uv run --locked python scripts/demo_client.py "Backend Engineer in Bangalore"
uv run --locked python scripts/demo_client.py "Engineer, Texas"
```

Use one Uvicorn worker. Runs, clarification checkpoints and SSE replay are held in memory. A restart expires those run URLs. Completed briefs and history are stored under `DATA_DIR` and remain available after restart.


## Run the React frontend

Start the fixture backend with the command above, then open a second terminal:

```sh
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173. During development, Vite proxies `/api` to `http://127.0.0.1:8000`, including the event stream. The production build uses same-origin `/api` by default. To use a separate backend origin, set `VITE_API_BASE_URL` to its origin (for example, `http://localhost:8000`) and include the frontend origin in the backend's CORS configuration. Configure the static host to serve `index.html` for browser routes, and keep buffering disabled on proxied SSE responses.

```sh
npm test
npm run typecheck
npm run lint
npm run build
```

## Part 9 offline verification

From the repository root, run the seeded fault scenarios and inspect the sample tool's options:

```sh
USE_FIXTURES=1 USE_FAKE_LLM=1 FALLBACK_PROVIDER=none LANGSMITH_TRACING=false PYTHONPATH=backend uv run --locked python scripts/chaos_run.py
PYTHONPATH=backend uv run --locked python scripts/run_sample.py --help
uv run --locked ruff check backend scripts
uv run --locked ruff format --check backend scripts
```

Run a single fault scenario with `--seed <number>`. API runs write private request, batch and timing metrics to `DATA_DIR/runs/<run_id>/metrics.json`. The sample script requires explicit live mode and an approved Adzuna allowance. Keep source audits local and review the provider's data-retention and redistribution terms before publishing any posting data. See the [edge-case matrix](docs/EDGE_CASES.md) and [design notes](docs/DESIGN_NOTES.md).

## Architecture and API

```mermaid
flowchart LR
    Intake --> Clarify{Need input?}
    Clarify -->|Yes| Pause[Interrupt and resume on same thread]
    Clarify -->|No| Plan
    Pause --> Plan
    Plan --> Fetch
    Fetch --> Dedupe
    Dedupe --> Enough{Enough relevant postings?}
    Enough -->|Broaden, at most twice| Fetch
    Enough -->|Continue with available evidence| Analyse[Parallel batches]
    Enough -->|No usable postings| Stop[Insufficient data or failure]
    Analyse --> Validate[Compute statistics and validate brief]
    Validate --> Export[JSON and Markdown]
```

Set `CORS_ORIGINS` to the frontend origin when serving the API separately. Keep credentials in backend `.env`; `VITE_API_BASE_URL` only sets the API origin. Offline mode uses neither provider key and `ADZUNA_HTTP_BUDGET=0` is the default. Live credentials are available from the [Adzuna developer portal](https://developer.adzuna.com/) and [OpenRouter keys](https://openrouter.ai/keys).

The frontend starts runs with `POST /api/runs`, reads snapshots at `GET /api/runs/{run_id}`, and streams `GET /api/runs/{run_id}/events` with `Last-Event-ID` replay. It posts to `/api/runs/{run_id}/resume` or `/stop` as needed. `GET /api/history`, `GET /api/briefs/{brief_id}` and the brief's `/export.json` and `/export.md` routes serve completed results.

## Reproduce the sample flows

With the fixture backend running, use the demo client commands above with `"Data Analyst, Bangalore"` and `"Engineer, Texas"`. In the ambiguous flow, select Software Engineer and Austin. Fixture runs demonstrate the workflow and use synthetic numbers. The [saved reports and verification](samples/README.md) contain the genuine Adzuna results, including the offline Bengaluru recovery. For an approved live rerun, use the guarded command below with a provider-confirmed allowance and a fresh output path. The placeholders must be replaced before running it.

```sh
USE_FIXTURES=0 USE_FAKE_LLM=0 FALLBACK_PROVIDER=none LANGSMITH_TRACING=false \
PYTHONPATH=backend uv run --locked python scripts/run_sample.py "<request>" \
  --live --llm-budget 12 --adzuna-budget 6 \
  --confirmed-adzuna-remaining <remaining> --output <new-output-path>
```

Adzuna coverage is limited to the configured supported countries. Its description snippets and missing explicit salary periods affect extraction and normalization. See the [write-up](docs/WRITEUP.md), [walkthrough](docs/DEMO_SCRIPT.md) and [assessment checklist](docs/CHECKLIST.md).
