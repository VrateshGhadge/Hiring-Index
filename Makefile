UV ?= uv

.PHONY: install dev test lint

install:
	$(UV) sync --locked

dev:
	$(UV) run --locked uvicorn --app-dir backend app.main:app --workers 1

test:
	$(UV) run --locked pytest

lint:
	$(UV) run --locked ruff check backend
	$(UV) run --locked ruff format --check backend
