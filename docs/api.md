# API reference

The API speaks JSON. In development it listens on `http://127.0.0.1:8000`, and <http://127.0.0.1:8000/docs> has an interactive version of this page.

| Route                                                 | Needs             | Audited as    |
| ----------------------------------------------------- | ----------------- | ------------- |
| [`GET /health`](#get-health)                          | nothing           |               |
| [`GET /health/ready`](#get-healthready)               | nothing           |               |
| [`GET /me`](#get-me)                                  | a signed-in user  |               |
| [`POST /orchestration/ping`](#post-orchestrationping) | `system:diagnose` | `system.ping` |
| [`GET /audit/events`](#get-auditevents)               | `audit:read`      | `audit.read`  |
| [`GET /audit/actions`](#get-auditactions)             | `audit:read`      |               |

## Authentication

Send an OpenID Connect access token that shows a second factor:

```sh
curl -H "Authorization: Bearer $(just token analyst)" http://127.0.0.1:8000/me
```

`just token` works only against the local dev realm. Wait 30 seconds between two tokens for the same user, because Keycloak accepts each one-time code once.

## Errors

Errors have the form `{"detail": ...}`. `detail` is a message, except on most 422 responses, where it lists each invalid field.

| Status | Meaning                                                                                                                     |
| ------ | --------------------------------------------------------------------------------------------------------------------------- |
| 401    | The token is missing or invalid, or shows no second factor. `WWW-Authenticate` then says `insufficient_user_authentication` |
| 403    | The user lacks the permission named in `detail`                                                                             |
| 422    | A parameter or the body is invalid                                                                                          |
| 503    | A service the request needs is down. If it is the audit log, the action was not taken                                       |
| 504    | A workflow did not finish in time                                                                                           |

## `GET /health`

Liveness: the process is up. It checks nothing else and answers `{"status": "ok"}`.

## `GET /health/ready`

Readiness: checks every backing service at once. Answers 200 when all are up and 503 when any is down, with the same body shape.

```json
{
  "status": "not_ready",
  "dependencies": {
    "postgres": { "status": "up", "latency_ms": 9.1, "error": null },
    "temporal": { "status": "up", "latency_ms": 6.3, "error": null },
    "redis": {
      "status": "down",
      "latency_ms": 2.4,
      "error": "ConnectionError"
    },
    "object_store": { "status": "up", "latency_ms": 31.0, "error": null },
    "identity_provider": { "status": "up", "latency_ms": 4.8, "error": null }
  }
}
```

`error` is `timeout` or the type of the error. The API's log names the same type and never the full message, which can quote a connection string.

## `GET /me`

The caller, as the API sees them. `roles` and `permissions` are empty for a user in no recognised group.

```json
{
  "subject": "0b7a1f1e-5b0c-4c57-9d0e-6f1f5a3c2d11",
  "username": "analyst",
  "name": "Ana Lyst",
  "email": "analyst@osint-poi.test",
  "roles": ["analyst"],
  "permissions": [
    "case:create",
    "case:execute",
    "case:read",
    "case:read-legal-basis"
  ]
}
```

## `POST /orchestration/ping`

Runs a workflow through Temporal and the worker, to prove that they are connected.

```sh
curl -X POST http://127.0.0.1:8000/orchestration/ping \
  -H "Authorization: Bearer $(just token admin)" \
  -H "Content-Type: application/json" \
  -d '{"message": "hi"}'
```

`message` is 1 to 200 characters. The answer is `{"workflow_id": "ping-…", "result": "pong: hi"}`. It is 504 if the workflow does not finish within 30 seconds, usually because no worker is running, and 503 if Temporal is unreachable or the action cannot be audited.

## `GET /audit/events`

Audit events, newest first. Every filter given must match.

| Parameter       | Value                                                               |
| --------------- | ------------------------------------------------------------------- |
| `actor_id`      | The user's `subject`, up to 255 characters                          |
| `case_id`       | A UUID                                                              |
| `action`        | One of the names from [`GET /audit/actions`](#get-auditactions)     |
| `occurred_from` | ISO 8601 with a time zone, inclusive                                |
| `occurred_to`   | ISO 8601 with a time zone, exclusive; must be after `occurred_from` |
| `before_seq`    | Only events older than this sequence number                         |
| `limit`         | 1 to 200, default 50                                                |

```json
{
  "events": [
    {
      "seq": 42,
      "occurred_at": "2026-12-24T09:30:00.123456Z",
      "actor_id": "0b7a1f1e-5b0c-4c57-9d0e-6f1f5a3c2d11",
      "action": "system.ping",
      "case_id": null,
      "ip_address": "127.0.0.1",
      "details": { "workflow_id": "ping-5e0c0a5e-6a43-4a0e-8b0f-0c1f2d3e4a5b" }
    }
  ],
  "next_before_seq": 42
}
```

To page, pass `next_before_seq` as `before_seq`. It is `null` on the last page. Pages stay stable while new events arrive.

Each call records an `audit.read` event with the filters used, so avoid polling this endpoint. To stream events elsewhere, use the [audit relay](operations.md#audit-forwarding).

## `GET /audit/actions`

Every action name the system can record, sorted: `["audit.read", "system.ping"]`.
