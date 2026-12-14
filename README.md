# Talent Market Scout

Talent Market Scout is a hiring research prototype. It will turn a role and location into a market brief backed by real job postings.

## Backend setup

Install Python 3.11 or newer, [uv](https://docs.astral.sh/uv/), and Make. From the repository root:

```sh
make install
make dev
curl -fsS http://localhost:8000/api/health
```

The health endpoint returns `{"status":"ok"}` and starts with blank credentials. Copy `.env.example` to `.env` when overriding settings. Add Adzuna and OpenRouter credentials locally for later live research. Leave credentials blank for scaffold checks.

```sh
make test
make lint
uv run --directory backend python -m app.scripts.export_schemas
```

## Current scope

Part 1 provides the backend scaffold, typed contracts, and health endpoint. The frontend still runs its mock flow independently from `frontend/`. The research graph, provider integrations, and live brief generation are pending.
