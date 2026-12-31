# Operations

> There is no supported production deployment yet: container images, Helm charts and metrics are planned in [#17](https://github.com/Ovotron-net/osint-poi/issues/17). This page covers what an operator can configure and observe today. See the [known gaps](security.md#known-gaps) before running it anywhere but a development machine.

## Processes

| Process    | Command                                    | Scaling                                                                               |
| ---------- | ------------------------------------------ | ------------------------------------------------------------------------------------- |
| API        | `python -m osint_poi`                      | Stateless. This command binds to `127.0.0.1:8000`                                     |
| Worker     | `python -m osint_poi.orchestration`        | Several can run: they share workflow tasks, and take turns at forwarding audit events |
| Web app    | any static file server, serving `web/dist` | Must answer unknown paths with `index.html`, because routes live in the browser       |
| Migrations | `alembic upgrade head` in `backend/`       | Run before starting a new version                                                     |

To bind the API elsewhere, run uvicorn directly:

```sh
uvicorn --factory osint_poi.app:create_app --host 0.0.0.0 --port 8000 \
  --proxy-headers --forwarded-allow-ips <proxy address>
```

Run this way, the application's own INFO messages, such as why a token was refused, appear only if you pass uvicorn a `--log-config` that sets up the root logger. `python -m osint_poi` sets it up itself.

Behind a reverse proxy, those last two options matter: they make audit events record the client's address and not the proxy's. Allow only the proxy's own address, and have the proxy overwrite `X-Forwarded-For`, or callers can forge theirs. Uvicorn trusts that header from `127.0.0.1` and `::1` by default, so pass `--no-proxy-headers` when there is no proxy.

## Backend settings

The API, the worker and the migrations read environment variables. The defaults match `compose.yaml`, so development needs none. Set every credential in any other environment. Lists and mappings are JSON.

| Variable                             | Default                   | Purpose                                                        |
| ------------------------------------ | ------------------------- | -------------------------------------------------------------- |
| `OSINT_DATABASE_URL`                 | the dev `osint_api` login | **Secret.** Application login; must be a member of `osint_app` |
| `OSINT_MIGRATIONS_DATABASE_URL`      | the dev owner login       | **Secret.** Schema owner; only migrations use it               |
| `OSINT_TEMPORAL_ADDRESS`             | `127.0.0.1:7233`          | Temporal host and port                                         |
| `OSINT_REDIS_URL`                    | the dev Redis             | **Secret.** Only the readiness check uses it today             |
| `OSINT_S3_ENDPOINT_URL`              | `http://127.0.0.1:9000`   | Only the readiness check uses object storage today             |
| `OSINT_S3_ACCESS_KEY`                | the dev key               | Object storage access key                                      |
| `OSINT_S3_SECRET_KEY`                | the dev secret            | **Secret.** Object storage secret key                          |
| `OSINT_READINESS_TIMEOUT_SECONDS`    | `3.0`                     | Limit for each readiness check                                 |
| `OSINT_OIDC_ISSUER`                  | the dev realm             | Issuer URL; must equal the `iss` claim of tokens               |
| `OSINT_OIDC_AUDIENCE`                | `osint-poi-api`           | Required `aud` claim                                           |
| `OSINT_OIDC_MFA_AMR`                 | `["otp", "hwk", "mfa"]`   | `amr` values that count as a second factor                     |
| `OSINT_OIDC_ROLES_CLAIM`             | `groups`                  | Token claim that holds the user's groups                       |
| `OSINT_OIDC_ROLE_MAPPING`            | the dev realm's groups    | Group to role, for example `{"g-osint": "analyst"}`            |
| `OSINT_CORS_ALLOWED_ORIGINS`         | the local web app         | Origins that may call the API from a browser                   |
| `OSINT_AUDIT_SINK`                   | `json-log`                | `json-log` or `webhook`; see [below](#audit-forwarding)        |
| `OSINT_AUDIT_WEBHOOK_URL`            | not set                   | **Secret.** Required for `webhook`                             |
| `OSINT_AUDIT_WEBHOOK_SECRET`         | not set                   | **Secret.** Key for the signature; required for `webhook`      |
| `OSINT_AUDIT_RELAY_BATCH_SIZE`       | `100`                     | Most events in one delivery                                    |
| `OSINT_AUDIT_RELAY_INTERVAL_SECONDS` | `1.0`                     | Wait between checks when there is nothing new                  |

The roles in a mapping are `analyst`, `reviewer_lead`, `auditor_dpo` and `admin`.

## Web app settings

Replace `config.json` beside `index.html`. It is read at startup, so changing it needs no rebuild.

```json
{
  "apiBaseUrl": "https://api.example.com",
  "oidc": {
    "authority": "https://id.example.com/realms/osint-poi",
    "clientId": "osint-poi-web"
  }
}
```

At the identity provider, the client must be public, use PKCE, and allow the redirect address `<web origin>/auth/callback` and the post-logout address `<web origin>/`. Its access tokens must carry the audience, the groups and an `amr` claim. Add the web origin to `OSINT_CORS_ALLOWED_ORIGINS`.

## Health checks

- Use `GET /health` for liveness. It checks no other service, so an outage elsewhere does not restart the API.
- Use `GET /health/ready` for readiness. It answers 503 and names the service that is down.
- The worker has no health endpoint. `POST /orchestration/ping` proves that one is running. It needs an admin's token and records an audit event.

## Audit forwarding

The worker forwards every audit event, in order and at least once. [Data model](data-model.md#forwarding-events) explains how.

- **`json-log`** writes one JSON object per line to the worker's standard output, with `"type": "audit_event"`. Ship it with your log collector. The worker's own messages go to standard error.
- **`webhook`** sends batches by `POST` to `OSINT_AUDIT_WEBHOOK_URL`. Any 2xx answer accepts the batch. Redirects are not followed.

### Verifying webhook deliveries

The body is `{"events": [...]}`. `X-OSINT-POI-Delivery` holds the batch's first and last `seq`, as in `101-200`. `X-OSINT-POI-Signature` is `sha256=` and the HMAC-SHA256 of the raw body, in hex:

```python
import hashlib
import hmac


def is_authentic(body: bytes, signature_header: str, secret: str) -> bool:
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature_header.encode())
```

Check the raw bytes before parsing them, and ignore any `seq` you have already stored.

### Checking for a backlog

```sql
SELECT c.sink, c.last_seq, c.updated_at,
       (SELECT count(*) FROM public.audit_events e WHERE e.seq > c.last_seq) AS waiting
FROM public.audit_delivery_cursors c;
```

A sink that is no longer configured keeps its row, so its count grows. That is harmless.

## Troubleshooting

```mermaid
flowchart TB
    start{What do you see?}
    start -->|Page says Failed to start| cfg[config.json is missing<br/>or invalid]
    start -->|API status is Unreachable| net{Does GET /health answer?}
    net -->|no| apidown[API is down:<br/>read its log]
    net -->|yes| cors[Web origin is not in<br/>OSINT_CORS_ALLOWED_ORIGINS]
    start -->|401 after signing in| tok[Read the reason in the API log:<br/>issuer, audience, expiry or amr]
    start -->|No role badge| map[Groups claim or<br/>OSINT_OIDC_ROLE_MAPPING]
    start -->|503| ready[GET /health/ready<br/>names the service]
    start -->|504 from the ping| worker[No worker is running]
```

| Symptom                                                | Cause and fix                                                                                                                                                                           |
| ------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 401 with `insufficient_user_authentication`            | The token has no accepted `amr` value. In Keycloak, set an authentication reference on each login step and add an AMR mapper to the client ([ADR-0007](adr/0007-keycloak-oidc-only.md)) |
| 503 `Audit log unavailable`                            | PostgreSQL is down, or the login is not a member of `osint_app`. The action was not taken, so it is safe to retry                                                                       |
| Worker stops at once, naming `OSINT_AUDIT_WEBHOOK_URL` | `OSINT_AUDIT_SINK=webhook` needs both the URL and the secret                                                                                                                            |
| Worker logs `audit delivery to webhook failed`         | The receiver is down or refusing. Delivery retries with a growing wait of up to 60 seconds, and nothing is lost                                                                         |
| `just migrate` says that `osint_app` does not exist    | The migrations did not finish. Fix the error above that line and run it again                                                                                                           |
| `just token` is refused                                | That one-time code was already used. Wait 30 seconds                                                                                                                                    |

## Backups

PostgreSQL holds all durable application data, so back it up. Restore into an empty database, before starting the API or the worker. After a restore, the cursor also goes back, so the SIEM receives some events twice, and new events may reuse `seq` numbers that it has already seen. Tell whoever runs the SIEM, or a receiver that ignores repeated `seq` values will drop the new events.
