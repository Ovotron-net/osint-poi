# Day-to-day commands. Run `just` to list them. Install just with
# `uv tool install rust-just` (or any method from https://just.systems).

set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

# List the recipes
default:
    @just --list --unsorted

# Install backend and web dependencies and the pre-commit hook
install:
    uv sync --directory backend
    pnpm --dir web install
    uv run --directory backend pre-commit install

# Start Postgres+AGE, Temporal, Redis and RustFS and wait until healthy
deps:
    docker compose up -d --wait

# Stop the backing services, keeping their data
down:
    docker compose down

# Stop the backing services and delete all their data
[confirm("Delete all local Postgres, Temporal, Redis and RustFS data? [y/N]")]
reset:
    docker compose down -v

# Apply database migrations and ensure the dev API database login (services must be running)
migrate:
    uv run --directory backend alembic upgrade head
    docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -q -U osint -d osint -f /osint-dev/app-login.sql

# Run everything: backing services, migrations, API, worker and web app
dev: deps migrate
    uv run --no-project python scripts/dev.py

# Print an access token for a dev user (analyst, reviewer, auditor, admin)
token user="analyst":
    @uv run --no-project python scripts/dev_token.py {{user}}

# Run only the API on http://127.0.0.1:8000
api:
    uv run --directory backend python -m osint_poi

# Run only the Temporal worker
worker:
    uv run --directory backend python -m osint_poi.orchestration

# Run only the web dev server on http://127.0.0.1:5173
web:
    pnpm --dir web dev --host 127.0.0.1 --port 5173 --strictPort

# Unit tests, backend and web (no containers needed)
test:
    uv run --directory backend pytest
    pnpm --dir web test:run

# Backend integration tests against the backing services
test-integration: deps migrate
    uv run --directory backend pytest -m integration

# Install the browser the end-to-end tests drive (once)
install-browsers:
    pnpm --dir web exec playwright install chromium

# Browser end-to-end tests: built web app, API, worker and the backing services
test-e2e: deps migrate build
    pnpm --dir web test:e2e

# Build the backend wheel and the static web app into their dist/ folders
build:
    uv build --directory backend --wheel
    pnpm --dir web build

# Lint and format checks, backend and web
lint:
    uv run --directory backend ruff check . ../scripts
    uv run --directory backend ruff format --check . ../scripts
    uv run --directory backend lint-imports
    pnpm --dir web lint
    pnpm --dir web format:check

# Format backend and web code in place
fmt:
    uv run --directory backend ruff format . ../scripts
    pnpm --dir web format

# Type checks, backend (strict mypy) and web (tsc)
typecheck:
    uv run --directory backend mypy
    pnpm --dir web typecheck

# Everything CI's checks run, except integration tests and the web build
check: lint typecheck test

# Everything CI runs
ci: check build test-integration test-e2e
