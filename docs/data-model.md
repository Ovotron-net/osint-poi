# Data model

One PostgreSQL 17 database holds everything ([ADR-0002](adr/0002-postgres-age-single-datastore.md)). The schema is defined only by the Alembic migrations in `backend/src/osint_poi/migrations/versions/`.

```mermaid
erDiagram
    AUDIT_EVENTS {
        bigint seq PK "set by the database"
        timestamptz occurred_at "set by the database"
        text actor_id "the OIDC subject"
        uuid case_id "null when no case is involved"
        text action
        inet ip_address "null when unknown"
        jsonb details "an object, never intelligence"
    }
    AUDIT_DELIVERY_CURSORS {
        text sink PK "json-log or webhook"
        bigint last_seq "highest seq the sink accepted"
        timestamptz updated_at
    }
    AUDIT_DELIVERY_CURSORS }o..o| AUDIT_EVENTS : "last_seq points at (no foreign key)"
```

| Migration                     | Adds                                                      |
| ----------------------------- | --------------------------------------------------------- |
| `0001_age_graph`              | The Apache AGE extension and an empty graph named `osint` |
| `0002_audit_events`           | `audit_events`, its triggers and the `osint_app` role     |
| `0003_audit_delivery_cursors` | `audit_delivery_cursors`                                  |

The graph has no node or edge types yet. `case_id` has no foreign key, because there is no case table yet.

## Database roles

```mermaid
flowchart LR
    mig[Migrations] -->|log in as| owner[osint<br/>schema owner]
    api[API and worker] -->|log in as| login[osint_api<br/>dev login]
    login -->|member of| approle[osint_app<br/>no login]
    owner -->|owns| tables[(Tables)]
    approle -->|"audit_events: SELECT, and INSERT of caller columns"| tables
    approle -->|"audit_delivery_cursors: SELECT, INSERT, UPDATE"| tables
```

Migrations create `osint_app` and grant it only what the application needs. Each deployment creates its own login and makes it a member. Locally, `postgres/dev-app-login.sql` does that.

## What the database guarantees

- **Events cannot be changed.** Triggers reject `UPDATE`, `DELETE` and `TRUNCATE` on `audit_events` for every role.
- **Callers cannot forge order or time.** `osint_app` may not supply `seq` or `occurred_at`.
- **`seq` follows commit order.** Inserts take a lock that they hold until commit, so an event with a lower `seq` never appears after a higher one. Gaps are possible and do not mean that an event is missing.
- **Cursors only move forward.** A trigger rejects moving `last_seq` back.

## Forwarding events

`audit_events` is also the outbox for the SIEM. The relay in the worker process works in batches, one transaction each:

```mermaid
sequenceDiagram
    autonumber
    participant R as Relay (worker)
    participant P as PostgreSQL
    participant S as Sink

    loop every interval, or at once after a full batch
        R->>P: begin, and lock this sink's cursor
        R->>P: read the next events after last_seq
        alt nothing new
            R->>P: commit
        else events found
            R->>S: deliver the batch in seq order
            alt accepted
                R->>P: move last_seq, commit
            else refused or unreachable
                R->>P: roll back
                R->>R: wait, doubling up to 60 seconds
            end
        end
    end
```

Delivery is in order and **at least once**. A batch is sent again if the worker stops between the sink accepting it and the commit, so receivers must ignore a `seq` they already have. Several workers can run: the lock makes them take turns.

Each sink has its own cursor. Switching to a sink that was never used forwards the whole log from the first event.

## Changing the schema

1. In `backend/`, run `uv run alembic revision -m "describe change"`.
2. Write `upgrade()` and `downgrade()`. Schema-qualify every name, as in `public.my_table`: the owner login shares its name with the graph's schema, so unqualified objects would land there.
3. Grant `osint_app` only what the code needs.
4. Run `just migrate`, then `just test-integration`. Those tests apply and reverse migrations on throwaway databases.
