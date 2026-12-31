# Development

## Set up

You need Docker, [uv](https://docs.astral.sh/uv/), Node 26 with pnpm (`web/package.json` pins the version) and [just](https://just.systems).

```sh
just install            # dependencies and the pre-commit hook
just install-browsers   # once, for the end-to-end tests
just dev                # everything, in one terminal
```

| Address                 | What it is                                          |
| ----------------------- | --------------------------------------------------- |
| <http://127.0.0.1:5173> | Web app                                             |
| <http://127.0.0.1:8000> | API, with interactive docs at `/docs`               |
| <http://127.0.0.1:8233> | Temporal UI                                         |
| <http://127.0.0.1:8180> | Keycloak, console login `admin` / `osint-dev-admin` |
| <http://127.0.0.1:9001> | Object storage console                              |

PostgreSQL listens on 5432, Temporal on 7233, Redis on 6379 and S3 on 9000. Every port is bound to localhost.

`just down` stops the services and keeps their data. `just reset` deletes the data after asking.

## Signing in locally

All four users have the password `osint-dev`. Add a user's key to an authenticator app for the one-time code:

| User       | Role          | Authenticator key                       |
| ---------- | ------------- | --------------------------------------- |
| `analyst`  | Analyst       | `N5ZWS3TUFVSGK5RNORXXI4BNMFXGC3DZON2A`  |
| `reviewer` | Reviewer/Lead | `N5ZWS3TUFVSGK5RNORXXI4BNOJSXM2LFO5SXE` |
| `auditor`  | Auditor/DPO   | `N5ZWS3TUFVSGK5RNORXXI4BNMF2WI2LUN5ZA`  |
| `admin`    | Admin         | `N5ZWS3TUFVSGK5RNORXXI4BNMFSG22LO`      |

Keycloak accepts each code once, so wait for the next one before signing in again as the same user. These credentials are public and for local use only.

## Tests

```mermaid
flowchart TB
    e2e["End to end · just test-e2e<br/>a real browser, the built web app, API, worker and services"]
    integration["Integration · just test-integration<br/>backend code against real services"]
    unit["Unit · just test<br/>no containers"]
    e2e --> integration --> unit
```

| Level       | Lives in                                    | Run one                                                                  |
| ----------- | ------------------------------------------- | ------------------------------------------------------------------------ |
| Unit        | `backend/tests/`, `web/src/**/*.test.ts(x)` | `uv run pytest tests/test_health.py`, `pnpm test:run src/config.test.ts` |
| Integration | `backend/tests/test_*_integration.py`       | `uv run pytest -m integration tests/test_audit_integration.py`           |
| End to end  | `web/e2e/`                                  | `pnpm test:e2e audit-log`                                                |

Run the backend commands in `backend/` and the web commands in `web/`. The workflow unit tests download Temporal's test server on first use, so they need internet access once.

**About the end-to-end tests:**

- They run against the production build. After changing web code, use `just test-e2e`, or run `pnpm build` before `pnpm test:e2e`.
- They reuse an API and web server that are already running, so they also work beside `just dev`. They then test the dev server and not the build.
- Each run signs in once per user with a real password and one-time code. A run started within 30 seconds of the last one waits for fresh codes.
- On failure, open the trace with `pnpm exec playwright show-trace test-results/<test>/trace.zip`.

## Before you push

`just check` covers lint, formatting, types and unit tests. `just fmt` fixes formatting. The pre-commit hook runs the checks for the parts you changed, and `just ci` runs everything that CI does.

```mermaid
flowchart LR
    push[Push or pull request] --> backend & web & e2e
    subgraph backend[backend.yml]
        direction TB
        b1[ruff, mypy, import rules, unit tests]
        b2[integration tests]
    end
    subgraph web[web.yml]
        w1[oxlint, prettier, tsc, vitest, build]
    end
    subgraph e2e[e2e.yml]
        x1[build, then browser tests]
    end
```

## Conventions

- Cite requirement IDs, such as `SEC-05`, in comments, commits and pull requests that implement one.
- Read the relevant [decision record](adr/) before changing a technology, and add a new record when a decision changes.
- Record an audit event before carrying out any security-relevant action. Add the action to `AuditAction`.
- Give each new endpoint a permission with `require(Permission.X)`, and never check a role name.
- Update these documents in the same pull request. `backend/tests/test_docs.py` catches missing routes, settings, permissions and broken links.
