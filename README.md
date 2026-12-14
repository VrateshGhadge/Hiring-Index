# Talent Market Scout

Talent Market Scout is a hiring research prototype. It will turn a role and location into a market brief backed by real job postings.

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

## Current scope

Parts 1 and 2 cover the backend scaffold, typed contracts, health endpoint, and jobs data layer. The research graph and live brief generation are pending.
