# Architecture

osint-poi is a modular monolith in one repository ([ADR-0003](adr/0003-modular-monolith-monorepo.md)). One Python codebase runs as two processes, the API and the worker. The web app is static files that talk to the API from the browser.

## What is built and what is planned

| Area                                                       | State   | Where                               |
| ---------------------------------------------------------- | ------- | ----------------------------------- |
| Sign-in with MFA, roles and permissions                    | Built   | `identity`, `web/src/lib/auth.ts`   |
| Append-only audit log, its viewer and SIEM forwarding      | Built   | `audit`, `web/src/routes/audit.tsx` |
| Workflow orchestration, proven by a ping workflow          | Built   | `orchestration`                     |
| Database migrations and an empty Apache AGE graph          | Built   | `migrations`, `graph`               |
| Health and readiness checks                                | Built   | `readiness`, `dependency_checks`    |
| Cases and the legal gate                                   | Planned | `cases`                             |
| Seed selector validation                                   | Planned | `seeds`                             |
| Connectors and the single egress client                    | Planned | `connectors`, `egress`              |
| Observation pipeline and entity resolution                 | Planned | `graph`, `entity_resolution`        |
| Evidence vault                                             | Planned | `evidence`                          |
| Dossier export, redaction and the retention purge          | Planned | not started                         |
| Production deployment (Kubernetes, Helm) and observability | Planned | not started                         |

The planned packages exist, but hold only a description of what they will own. The [roadmap issue](https://github.com/Ovotron-net/osint-poi/issues/1) tracks the work.

## The running system

Solid arrows carry traffic today. Dotted arrows are only health checks: the API confirms that Redis and object storage answer, and nothing uses them yet.

```mermaid
flowchart LR
    user([User's browser])

    subgraph app[osint-poi]
        web[Web app<br/>static files]
        api[API<br/>FastAPI]
        worker[Worker<br/>Temporal + audit relay]
    end

    subgraph services[Backing services]
        keycloak[Keycloak<br/>OIDC provider]
        temporal[Temporal]
        postgres[(PostgreSQL 17<br/>+ Apache AGE)]
        redis[(Redis)]
        s3[(Object storage<br/>RustFS or S3)]
    end

    siem[SIEM or log pipeline]

    user -->|loads| web
    user -->|signs in, code + PKCE| keycloak
    user -->|JSON with bearer token| api
    api -->|signing keys| keycloak
    api -->|starts workflows| temporal
    api -->|writes and reads audit events| postgres
    worker -->|polls for tasks| temporal
    worker -->|reads new audit events| postgres
    worker -->|forwards audit events| siem
    api -.-> redis
    api -.-> s3
```

- The **web app** is served from its own origin ([ADR-0005](adr/0005-static-spa-on-cdn.md)). It reads the API address and sign-in settings from `config.json` at startup, so one build works in every environment.
- The **API** checks each caller's token and permissions, records an audit event, then acts.
- The **worker** runs workflows and activities ([ADR-0001](adr/0001-temporal-for-orchestration.md)). The same process forwards audit events.
- **PostgreSQL** is the only store for case data and the graph ([ADR-0002](adr/0002-postgres-age-single-datastore.md)).

## A request, end to end

The ping is the smallest action that uses every part, and later features follow the same order: authenticate, authorize, audit, act.

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant A as API
    participant K as Keycloak
    participant P as PostgreSQL
    participant T as Temporal
    participant W as Worker

    C->>A: POST /orchestration/ping with a bearer token
    opt signing keys not cached
        A->>K: fetch discovery document and keys
        K-->>A: keys
    end
    A->>A: check signature, issuer, audience, expiry and MFA
    A->>A: check the system:diagnose permission
    A->>T: connect, if not connected yet
    A->>P: insert the audit event
    alt event could not be recorded
        A-->>C: 503, and no workflow starts
    else recorded
        A->>T: start PingWorkflow
        T->>W: run the ping activity
        W-->>T: "pong"
        T-->>A: workflow result
        A-->>C: 200 with the result
    end
```

A failed token check answers 401 and a missing permission answers 403, both before anything is recorded.

## Backend modules

Each component of the specification is one package under `backend/src/osint_poi/`. A package's public interface is its `__init__.py`; every other file in it starts with `_` and is private.

```mermaid
flowchart TB
    subgraph root[Composition root]
        app[app]
        checks[dependency_checks]
        ready[readiness]
        mig[migrations]
    end

    subgraph built[Components with code]
        identity[identity]
        audit[audit]
        orchestration[orchestration]
        graphc[graph]
    end

    subgraph planned[Components still to build]
        direction LR
        cases ~~~ seeds ~~~ connectors
        entity_resolution ~~~ evidence ~~~ egress
    end

    settings[settings]

    app --> checks
    app --> ready
    checks --> ready
    app --> identity
    app --> audit
    app --> orchestration
    checks --> identity
    orchestration --> audit
    app --> settings
    checks --> settings
    mig --> settings
    audit --> settings
    orchestration --> settings
```

`uv run lint-imports`, part of `just lint`, enforces three rules:

1. A component imports another only through its package, never its private modules.
2. No component imports the composition root.
3. `settings` imports no component.

## Web app

The app uses React, TanStack Router and TanStack Query. The root route is the guard: every page needs a signed-in user, and only `/auth/callback` is exempt.

```mermaid
flowchart TB
    main[main.tsx] -->|fetches| config[config.json]
    main --> router[Router]
    router --> guard{Signed in?}
    guard -->|no| idp[Redirect to Keycloak]
    idp --> callback["/auth/callback"]
    callback -->|page asked for| router
    guard -->|yes| layout[Header, navigation, user menu]
    layout --> home["/ : API status"]
    layout --> audit["/audit : audit log"]
    home --> client[API client<br/>adds the bearer token]
    audit --> client
    layout -->|GET /me for roles and permissions| client
    client --> api[API]
```

Pages and links are shown according to the permissions that `GET /me` reports. That is a convenience only: the API checks every call itself.

## Where the design is heading

This is the planned collection flow, from the [specification](osint_platform_technical_specification.md). **None of it is implemented.** It is here because the module boundaries above were drawn for it.

```mermaid
flowchart LR
    intake[Case intake<br/>legal basis required] --> seeds[Seed validation]
    seeds --> run[Collection run<br/>Temporal workflow]
    run --> conn[Connectors]
    conn --> egress[Egress proxy<br/>fails closed]
    egress --> sources[(Open sources)]
    conn --> vault[(Evidence vault<br/>write once)]
    conn -->|observation events| er[Entity resolution]
    er -->|0.85 and above| subject[Suggested-verified]
    er -->|0.50 to 0.85| review[Review queue]
    er -->|below 0.50| noise[Filtered as namesake]
    subject --> kg[(Entity graph)]
    review -->|analyst confirms| kg
    kg --> dossier[Dossier]
    vault --> dossier
```
