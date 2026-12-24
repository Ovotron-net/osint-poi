# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

Early skeleton (epic #2). The engineering spec at `docs/osint_platform_technical_specification.md` is the source of truth for what gets built. So far these exist: the backend walking skeleton with enforced module boundaries, the local dependency stack, database migrations (with the AGE graph), the Temporal worker with a ping workflow, and the frontend skeleton in `web/`. The `just` recipes are still to come (#28).

## Commands

Local backing services (run from the repo root; needs Docker). These are Postgres + AGE, Temporal with its UI on http://127.0.0.1:8233, Redis, and RustFS (S3) with its console on http://127.0.0.1:9001. All ports bind to localhost only:

- Start and wait until healthy: `docker compose up -d --wait`
- Stop, keeping data: `docker compose down`
- Reset all data: `docker compose down -v`

Backend (run from `backend/`; uv manages Python and dependencies):

- Install: `uv sync`
- Run the API on http://127.0.0.1:8000: `uv run python -m osint_poi`
- Run the Temporal worker (separate process; needs the backing services): `uv run python -m osint_poi.orchestration`. Check the wiring with `POST /orchestration/ping` and `{"message": "hi"}`; the run shows in the Temporal UI. The API returns 504 after 30 s if no worker is running.
- Unit tests (no containers needed; Temporal workflow tests download Temporal's test server on first run): `uv run pytest`
- Integration tests (start the backing services first): `uv run pytest -m integration`
- Apply database migrations (backing services must be running): `uv run alembic upgrade head`. Create a new one with `uv run alembic revision -m "describe change"`. Migrations live in `backend/src/osint_poi/migrations/versions/`. Migration tests run against a throwaway database, never the dev one.
- Readiness of every dependency: `GET /health/ready`, which returns 503 if any dependency is down. Settings come from `OSINT_*` environment variables (see `backend/src/osint_poi/settings.py`); the defaults match the dev credentials in `compose.yaml`.
- A single test: `uv run pytest tests/test_health.py::test_health_returns_ok`
- Lint and format: `uv run ruff check` and `uv run ruff format` (CI uses `ruff format --check`)
- Type check (strict): `uv run mypy`
- Module boundaries: `uv run lint-imports`

Frontend (run from `web/`; Node 26 and pnpm, version pinned in `package.json`):

- Install: `pnpm install`
- Dev server on http://127.0.0.1:5173 (start the API too): `pnpm dev`. The page reads the API address from `public/config.json` at startup, never from build-time variables (ADR-0005). The API only answers origins in `OSINT_CORS_ALLOWED_ORIGINS` (a JSON list; the default is the Vite dev server).
- Tests: `pnpm test:run`, or watch mode with `pnpm test`. A single file: `pnpm test:run src/config.test.ts`
- Lint (oxlint, config in `.oxlintrc.json`), format check, type check: `pnpm lint`, `pnpm format:check` (`pnpm format` to fix), `pnpm typecheck`
- Static build into `dist/`: `pnpm build`
- Add a shadcn component (Base UI flavour): `pnpm exec shadcn add <name>`. Routes are files in `src/routes/`; the TanStack Router plugin regenerates `src/routeTree.gen.ts`, which is committed.

Pre-commit runs the same checks as CI (`.github/workflows/backend.yml` and `web.yml`). Install it once with `uv run --directory backend pre-commit install`.

Requirements in the spec have IDs (`TR-ING-*`, `TR-OPS-*`, `TR-DAT-*`, `TR-ER-*`, `TR-FOR-*`, `TR-UI-*`, `SEC-*`). Cite these IDs in code comments, commits and PRs when work implements one.

## What the system is

A Person-of-Interest OSINT platform. An analyst opens a case with a lawful basis and enters seed selectors (name, email, phone, username, location, org/ID, image). The platform runs connectors asynchronously, normalizes the results into a provenance-tracked property graph, scores each record against the subject to separate the subject from namesakes, keeps forensic evidence in WORM storage, and builds dossiers.

Chosen stack: a monorepo holding a modular monolith, with one Python 3.12+ backend (FastAPI, Pydantic v2) that runs both the API and the Temporal workers, plus a static single-page app in `web/` (React 19, Vite, TanStack Router and Query, Tailwind v4, shadcn on Base UI, react-hook-form, Sigma.js for the graph). The SPA is served from a CDN on a different origin than the API, and loads its runtime settings from `config.json` (ADR-0005). Other pieces: Temporal for orchestration, PostgreSQL 17 with Apache AGE as the single store for case data and the graph, Redis cache, RustFS (self-hosted) or AWS S3 with Object Lock (ADR-0006), Playwright in ephemeral containers, and OpenSearch for adverse media. Deployment is Kubernetes/Helm, either single-tenant VPC or air-gapped. The reasons for these choices are in `docs/adr/`. Read the ADRs before changing any of them.

**Module boundaries (ADR-0003):** the backend has one package per spec component under `backend/src/osint_poi/`: `identity`, `cases`, `seeds`, `orchestration`, `connectors`, `graph`, `entity_resolution`, `evidence` and `egress`.
- A component's public interface is its package `__init__.py` and `__all__`. Everything else in it is a `_private` module.
- Other components import only from the package, for example `from osint_poi.graph import GRAPH_NAME`, never from `osint_poi.graph._age`.
- Components never import the composition root: `app`, `dependency_checks`, `readiness` or the migrations. `settings` is shared.
- import-linter enforces these rules (`uv run lint-imports`, in pre-commit and CI). `tests/test_module_layout.py` fails if a component gains a public submodule.

All connector HTTP goes through the single SDK egress client (ADR-0004). Connectors never build their own HTTP clients.

The roadmap is tracked as epics in GitHub Issues under the "Roadmap: POI OSINT platform" parent issue, with labels `epic` and `phase-N`. Break an epic into tickets with `/to-tickets` before starting work on it.

## Architectural invariants (these span components and are easy to break)

- **Connector plugin boundary (TR-ING-01):** every source implements `validate_input()`, `execute_query()`, `normalize_output()` and `health_check()`. Adding a source must never require changes to the orchestration core.
- **Pivot depth gating (TR-ING-02):** multi-hop pivots default to at most 2 hops. Hop 3 and beyond needs manual approval from a Reviewer/Lead.
- **One internal event contract:** connectors emit the Normalized Observation Event (spec §4.2), which holds `entities` with `temp_id`s plus `relationships`, tied to an `evidence_bundle_sha256`. The graph pipeline consumes only this shape.
- **Provenance on every attribute (TR-DAT-02):** every node property and edge carries `source_connector`, `source_url`, `collected_at_utc`, `evidence_artifact_id` and `confidence_score`.
- **Explainable entity resolution (TR-ER-01..03):** the score is a weighted sum of feature matches minus contradiction penalties, clamped to [0, 1]. Buckets: ≥0.85 auto-links as *Suggested-Verified*, 0.50–0.85 goes to the Review Queue, and <0.50 is filtered as namesake noise. Store the feature vector behind every score. Opaque LLM merges are prohibited.
- **Legal gate before any collection (TR-UI-01, SEC-01/02):** no run without a `case_id`, a `legal_basis` enum (`CANDIDATE_CONSENT`, `FRAUD_INVESTIGATION`, `KYC_EDD`, `THREAT_ASSESSMENT`) and a justification or authorization reference. `CONFIDENTIAL` cases use explicit ACLs.
- **Egress is fail-closed (TR-OPS-02/03):** all outbound OSINT traffic goes through the egress proxy gateway, with no fallback to host IPs. Connectors must stay passive and unauthenticated (or use licensed APIs) so the target is never tipped off.
- **Downloaded files are hostile (TR-OPS-04):** malware scanning (ClamAV/YARA) and CDR/rasterization run before an analyst views any file.
- **Evidence bundles are atomic and immutable (TR-FOR-01/02):** each bundle holds a screenshot, the DOM/WARC and headers, and a manifest with SHA-256 hashes of every file. Bundles are written to Object Lock storage. Redactions create derivatives and never modify the raw evidence.
- **Data guardrails at ingestion (TR-ING-04, SEC-07):** drop plaintext leaked passwords. Flag special-category data and minors' PII for review.
- **Audit and retention (SEC-05/06):** every dispatch, seed queried, merge, evidence view, redaction and download writes an append-only audit event. `retention_expires_at` comes from the case's legal basis, and a daily purge (unless `legal_hold`) deletes the case's graph, DB, cache and WORM data and issues a Certificate of Destruction.
- **Secrets (SEC-04):** API keys and proxy credentials come from a secrets manager at runtime and never appear in logs or UI payloads.
- **Fault isolation (§6):** each task times out after 30 s by default. A failed connector or browser yields partial results and does not fail the whole run.

## Delivery phases (spec §8)

1. MVP: case intake with legal gating, RBAC/audit, connector SDK, 5–8 REST connectors, Postgres/graph storage, deterministic matching, basic PDF export.
2. Playwright workers, egress gateway, WARC/WORM vault, WebGL graph UI, probabilistic ER review queue.
3. Perceptual image hashing, Redaction Studio, retention purge engine, STIX 2.1 and SIEM integration.

Build in phase order unless told otherwise.

## Agent skills

### Issue tracker

Issues are tracked in GitHub Issues for `Ovotron-net/osint-poi`, via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default triage labels are used as-is (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
