# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

The Phase 0 foundation is built: the repo skeleton and local dev environment (epic #2), and sign-in, RBAC and the audit log (epic #3). Feature work continues with the Phase 1 epics; `docs/architecture.md` lists what is built and what is planned. The engineering spec at `docs/osint_platform_technical_specification.md` is the source of truth for what gets built.

## Commands

Prerequisites: Docker, [uv](https://docs.astral.sh/uv/), Node 26 with pnpm (the pnpm version is pinned in `web/package.json`), and `just` (`uv tool install rust-just`, or any method from https://just.systems).

From a fresh clone, at the repo root:

1. `just install`: backend and web dependencies, plus the pre-commit hook.
2. `just dev`: starts the backing services, applies migrations, then runs the API (http://127.0.0.1:8000), the Temporal worker and the web app (http://127.0.0.1:5173) in one terminal, each line prefixed with its process name. Ctrl-C stops all three, and so does any one of them crashing. The web page should show the API as Healthy.

Run `just` to list every recipe. Day to day:

- `just check`: lint, format check, type checks and unit tests for backend and web (what CI's checks job runs, minus integration tests and the web build).
- `just test`, `just lint`, `just typecheck`, `just fmt` (formats in place).
- `just test-integration`: backend integration tests; starts the backing services and migrates first.
- `just test-e2e`: Playwright tests in `web/e2e/` that drive a browser through the built web app, the API, the worker and Keycloak (run `just install-browsers` once first).
- `just build`: the backend wheel and the static web app. `just ci`: everything CI runs.
- `just api`, `just worker`, `just web`: run one process on its own.
- `just deps`, `just down`, `just reset`: start the backing services, stop them keeping data, or stop them and delete all data (asks first). `just migrate` applies migrations.

The backing services are Postgres + AGE, Temporal (UI on http://127.0.0.1:8233), Redis, RustFS (S3, console on http://127.0.0.1:9001) and Keycloak (http://127.0.0.1:8180, admin console login `admin` / `osint-dev-admin`), defined in `compose.yaml`. All ports bind to localhost only. `just dev` launches the three processes through `scripts/dev.py`.

Sign-in (ADR-0007): Keycloak's dev realm `osint-poi` is imported from `keycloak/osint-poi-realm.json` each time its container is recreated (it has no volume). The users `analyst`, `reviewer`, `auditor` and `admin` all have the password `osint-dev` and require a TOTP code. To sign in through a browser, add the user's key to an authenticator app: analyst `N5ZWS3TUFVSGK5RNORXXI4BNMFXGC3DZON2A`, reviewer `N5ZWS3TUFVSGK5RNORXXI4BNOJSXM2LFO5SXE`, auditor `N5ZWS3TUFVSGK5RNORXXI4BNMF2WI2LUN5ZA`, admin `N5ZWS3TUFVSGK5RNORXXI4BNMFSG22LO`. For curl, `just token <user>` prints an access token, for example `curl -H "Authorization: Bearer $(just token analyst)" http://127.0.0.1:8000/me`. Keycloak refuses a TOTP code that was already used, so wait 30 s between two sign-ins as the same user. These credentials are dev-only.

Backend (`backend/`; uv manages Python and dependencies). Run these from `backend/`:

- A single test: `uv run pytest tests/test_health.py::test_health_returns_ok`. Unit tests need no containers; Temporal workflow tests download Temporal's test server on first run. Integration tests are marked `integration` and skipped unless you pass `-m integration`.
- New migration: `uv run alembic revision -m "describe change"`. Migrations live in `backend/src/osint_poi/migrations/versions/`. Migration tests run against a throwaway database, never the dev one. Schema-qualify every name in migrations (`public.x`): the dev owner login `osint` shares its name with the AGE graph's schema, so unqualified objects land in the graph schema.
- Module boundaries: `uv run lint-imports` (part of `just lint`).
- Settings come from `OSINT_*` environment variables (see `backend/src/osint_poi/settings.py`); the defaults match the dev credentials in `compose.yaml`. `GET /health` and `GET /health/ready` are public; every other route needs a bearer token whose `amr` claim shows MFA, otherwise 401. Authorization checks permissions, never role names: an endpoint declares `require(Permission.X)` and gets 403 without it. The role-to-permission matrix (SEC-01) is `ROLE_PERMISSIONS` in the `identity` component; roles come from the token's `groups` claim through `OSINT_OIDC_ROLE_MAPPING` (dev realm: `analysts`, `reviewers`, `auditors`, `admins`). The ping needs `system:diagnose`, so only `admin` may run it. `GET /health/ready` reports every dependency, the identity provider included, and returns 503 if any is down. `GET /me` returns the caller. `POST /orchestration/ping` with `{"message": "hi"}` runs a workflow through the worker (visible in the Temporal UI) and returns 504 after 30 s if no worker is running. Unit tests sign their own tokens (see `tests/auth_helpers.py`); integration tests get real ones from Keycloak.
- Database logins: the API connects as `osint_api` (`OSINT_DATABASE_URL`), a member of the `osint_app` role, which migrations grant only what the app needs; migrations connect as the owner `osint` (`OSINT_MIGRATIONS_DATABASE_URL`). `just migrate` also creates the dev-only `osint_api` login (`postgres/dev-app-login.sql`).
- Audit (SEC-05): an endpoint records the action with `AuditLog.record(actor_id=principal.subject, action=AuditAction.X, ip_address=client_ip(request), ...)` before carrying it out, and refuses with 503 if recording fails. Add new actions to `AuditAction`. `audit_events` rejects UPDATE, DELETE and TRUNCATE for every role, and `osint_app` can only insert the caller columns, so `seq` and `occurred_at` always come from the database. The Auditor/DPO reads every event (`GET /audit/events`, filtered and paged newest first by a `before_seq` cursor; each read is itself audited), so `details` must never carry case intelligence such as selector values or results: refer to them by ID. The worker process forwards every event to a SIEM sink, in `seq` order and at least once (`AuditRelay`; the audit table is the outbox, `audit_delivery_cursors` holds one cursor per sink): `OSINT_AUDIT_SINK=json-log` (default, JSON lines on the worker's stdout) or `webhook` with `OSINT_AUDIT_WEBHOOK_URL` and `OSINT_AUDIT_WEBHOOK_SECRET` (HMAC-SHA256 in `X-OSINT-POI-Signature`; receivers deduplicate on `seq`). Workflow code never imports `audit`; the worker passes it through the Temporal sandbox. Unit tests use `tests/audit_helpers.py`.

Frontend (`web/`). Run these from `web/`:

- A single test file: `pnpm test:run src/config.test.ts`; watch mode: `pnpm test`.
- Static build into `dist/`: `pnpm build`.
- The page reads the API address and the OIDC authority and client ID from `public/config.json` at startup, never from build-time variables (ADR-0005).
- Sign-in (SEC-01): every route needs a signed-in user; the root route's guard sends others to Keycloak (Authorization Code + PKCE, `osint-poi-web` client), and `/auth/callback` returns them to the page they asked for. Tokens live in memory only, so a reload signs in again through Keycloak's session without a prompt; they renew with the refresh token. Call the API through `apiFetch` in `src/lib/api.ts`, which adds the bearer token. Components get the `Auth` object from the router context; tests use `fakeAuth` from `src/test-auth.ts`. Show roles from `GET /me`, which is what the server enforces; read it through `meQuery` and gate pages and links on `hasPermission(me, Permission.X)` (the API enforces it as well). The API only answers origins in `OSINT_CORS_ALLOWED_ORIGINS` (a JSON list; the default is the Vite dev server).
- Lint is oxlint (config in `.oxlintrc.json`); formatting is Prettier.
- Add a shadcn component (Base UI flavour): `pnpm exec shadcn add <name>`. Routes are files in `src/routes/`; the TanStack Router plugin regenerates `src/routeTree.gen.ts`, which is committed.

Pre-commit runs the same checks as CI's `backend.yml` and `web.yml`, minus integration tests and the web build; `just install` sets it up. `.github/workflows/e2e.yml` runs the browser tests.

Documentation lives in `docs/` (index: `docs/README.md`). `backend/tests/test_docs.py` fails when a route, setting, permission or link there no longer matches the code, so update the docs in the same change.

Requirements in the spec have IDs (`TR-ING-*`, `TR-OPS-*`, `TR-DAT-*`, `TR-ER-*`, `TR-FOR-*`, `TR-UI-*`, `SEC-*`). Cite these IDs in code comments, commits and PRs when work implements one.

## What the system is

A Person-of-Interest OSINT platform. An analyst opens a case with a lawful basis and enters seed selectors (name, email, phone, username, location, org/ID, image). The platform runs connectors asynchronously, normalizes the results into a provenance-tracked property graph, scores each record against the subject to separate the subject from namesakes, keeps forensic evidence in WORM storage, and builds dossiers.

Chosen stack: a monorepo holding a modular monolith, with one Python 3.12+ backend (FastAPI, Pydantic v2) that runs both the API and the Temporal workers, plus a static single-page app in `web/` (React 19, Vite, TanStack Router and Query, Tailwind v4, shadcn on Base UI, react-hook-form, Sigma.js for the graph). The SPA is served from a CDN on a different origin than the API, and loads its runtime settings from `config.json` (ADR-0005). Other pieces: Keycloak as the reference OIDC provider, with the app speaking OIDC only and SAML brokered by Keycloak (ADR-0007); Temporal for orchestration, PostgreSQL 17 with Apache AGE as the single store for case data and the graph, Redis cache, RustFS (self-hosted) or AWS S3 with Object Lock (ADR-0006), Playwright in ephemeral containers, and OpenSearch for adverse media. Deployment is Kubernetes/Helm, either single-tenant VPC or air-gapped. The reasons for these choices are in `docs/adr/`. Read the ADRs before changing any of them.

**Module boundaries (ADR-0003):** the backend has one package per spec component under `backend/src/osint_poi/`: `identity`, `audit`, `cases`, `seeds`, `orchestration`, `connectors`, `graph`, `entity_resolution`, `evidence` and `egress`.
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
