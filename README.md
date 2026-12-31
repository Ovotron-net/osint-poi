# osint-poi

A Person-of-Interest OSINT platform. An analyst opens a case with a lawful basis and enters what is known about a person. The platform collects from open sources, separates the subject from namesakes, preserves the evidence and builds a dossier.

**Status:** the foundation is built: sign-in with mandatory MFA, roles and permissions, an append-only audit log with SIEM forwarding, workflow orchestration, database migrations and the web app shell. Cases, connectors, the entity graph and dossiers are [planned](docs/architecture.md#what-is-built-and-what-is-planned) and not in the code yet.

## Quick start

You need Docker, [uv](https://docs.astral.sh/uv/), Node 26 with pnpm, and [just](https://just.systems) (`uv tool install rust-just`).

```sh
just install   # dependencies and the pre-commit hook
just dev       # services, migrations, API, worker and web app; Ctrl-C stops them
```

Open <http://127.0.0.1:5173> and sign in as `analyst` with the password `osint-dev`. You also need a one-time code: [development.md](docs/development.md#signing-in-locally) has the key for your authenticator app.

## Everyday commands

| Command                 | What it does                                   |
| ----------------------- | ---------------------------------------------- |
| `just check`            | Lint, format check, type checks and unit tests |
| `just fmt`              | Format backend and web code in place           |
| `just build`            | Build the backend wheel and the static web app |
| `just test-integration` | Backend tests against the real services        |
| `just test-e2e`         | Browser tests of the whole system              |
| `just ci`               | Everything CI runs                             |

`just` on its own lists the rest.

## Documentation

Start at [docs/README.md](docs/README.md). It covers architecture, security, the API, the data model, development and operations.
