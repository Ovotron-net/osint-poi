# Security

This describes the controls in the code today, with the requirement each one implements, and then [what is missing](#known-gaps).

## Trust boundaries

```mermaid
flowchart LR
    subgraph untrusted[Untrusted]
        browser[Browser]
    end
    subgraph idpzone[Identity provider]
        keycloak[Keycloak]
    end
    subgraph trusted[Application network]
        api[API]
        worker[Worker]
        db[(PostgreSQL)]
    end
    subgraph external[External]
        siem[SIEM]
    end

    browser -->|"1. password + one-time code"| keycloak
    browser -->|"2. access token, CORS allowlist"| api
    api -->|"3. public signing keys"| keycloak
    api -->|"4. least-privilege login"| db
    worker -->|"4. least-privilege login"| db
    worker -->|"5. HMAC-signed batches"| siem
```

## Signing in (SEC-01)

The web app is a public OpenID Connect client using Authorization Code with PKCE. Customers with a SAML-only provider connect it through Keycloak ([ADR-0007](adr/0007-keycloak-oidc-only.md)).

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant W as Web app
    participant K as Keycloak
    participant A as API

    U->>W: open /audit
    W->>W: no user in memory, so save the page asked for
    W->>K: redirect with a PKCE challenge
    U->>K: password
    U->>K: one-time code
    K-->>W: redirect to /auth/callback with a code
    W->>K: exchange the code and PKCE verifier
    K-->>W: access, ID and refresh tokens
    W->>W: keep the tokens in memory only
    W->>A: GET /me with the access token
    A-->>W: roles and permissions
    W-->>U: /audit
```

- **Tokens stay in memory.** They are never written to web storage. A reload goes back through Keycloak, whose own session makes it silent.
- **The return address is checked.** After sign-in, the app follows only paths on its own origin.
- **MFA is enforced twice.** Keycloak asks for the second factor, and the API refuses a token whose `amr` claim lists none of the accepted methods. A loosened login flow at the provider therefore does not open the API.

## What the API checks

For every protected route, in this order:

```mermaid
flowchart TB
    req[Request] --> has{Bearer token?}
    has -->|no| e401[401]
    has -->|yes| alg{Asymmetric algorithm?}
    alg -->|no| e401
    alg -->|yes| sig{Signed by a<br/>published key?}
    sig -->|no| e401
    sig -->|yes| claims{Issuer, audience<br/>and expiry right?}
    claims -->|no| e401
    claims -->|yes| mfa{Second factor<br/>in amr?}
    mfa -->|no| step[401 with a<br/>step-up challenge]
    mfa -->|yes| perm{Has the<br/>permission?}
    perm -->|no| e403[403]
    perm -->|yes| audit{Audit event<br/>recorded?}
    audit -->|no| e503[503, action not taken]
    audit -->|yes| act[Act]
```

The API caches the provider's signing keys for five minutes, so a key withdrawn there stops being accepted within that time. While the provider returns no key set, because it is down or disabled, the API keeps using the last keys it fetched for up to 15 minutes, so a restart of the provider does not sign everyone out. To cut off access at once, restart the API as well.

`GET /me` needs no permission, and `GET /me` and `GET /audit/actions` are not audited. A refused token gets the same message whatever was wrong with it; the reason goes to the API log.

`GET /health` and `GET /health/ready` are public. So are FastAPI's generated `/docs`, `/redoc` and `/openapi.json`, which describe the API but return no data.

## Roles and permissions

Roles come from the provider's groups through `OSINT_OIDC_ROLE_MAPPING`. The application stores no users. Endpoints check permissions and never role names, so the matrix in `identity/_permissions.py` is the only place to change who may do what.

| Permission               | Analyst | Reviewer/Lead | Auditor/DPO | Admin | Used by an endpoint today |
| ------------------------ | :-----: | :-----------: | :---------: | :---: | :-----------------------: |
| `case:create`            |   yes   |               |             |       |                           |
| `case:execute`           |   yes   |               |             |       |                           |
| `case:read`              |   yes   |      yes      |             |       |                           |
| `case:read-legal-basis`  |   yes   |      yes      |     yes     |       |                           |
| `case:unlock-restricted` |         |      yes      |             |       |                           |
| `pivot:approve-deep`     |         |      yes      |             |       |                           |
| `dossier:approve`        |         |      yes      |             |       |                           |
| `audit:read`             |         |               |     yes     |       |            yes            |
| `connector:configure`    |         |               |             |  yes  |                           |
| `system:configure`       |         |               |             |  yes  |                           |
| `system:diagnose`        |         |               |             |  yes  |            yes            |

A user in several groups holds the permissions of all of them. A user in none can sign in, but holds no permission.

## Audit log (SEC-05)

- **Record first.** An event is stored before its action happens. If it cannot be stored, the action is refused with 503.
- **Append-only for every role.** Database triggers reject `UPDATE`, `DELETE` and `TRUNCATE`, even from the table's owner. The database sets the sequence number and time.
- **Reading is audited.** Each read of the log records who read it and with which filters.
- **No case intelligence.** Auditors read every event but may not see raw intelligence, so `details` refers to things by ID and never holds selector values or results.
- **Forwarded outside.** The worker sends each event to a SIEM. This is what makes tampering by a database superuser detectable, because a superuser can switch triggers off.

[Data model](data-model.md#forwarding-events) explains the delivery guarantees, and [Operations](operations.md#verifying-webhook-deliveries) shows how a receiver checks a signature.

## Secrets (SEC-04)

Settings that hold credentials are typed as secrets, so printing the settings masks them. Readiness responses, and the log lines for failed readiness checks and audit reads and writes, give only an error's type, and webhook errors only the host, because full messages can quote connection strings or tokens.

The passwords and TOTP keys in `compose.yaml`, `postgres/dev-app-login.sql` and `keycloak/osint-poi-realm.json` are public and for local use only. The realm file also contains a password-grant client for tests. **Never import it into a real deployment.**

## Known gaps

| Gap                                                                                   | Consequence today                                                               | Planned in                                                |
| ------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------- | --------------------------------------------------------- |
| No production packaging, TLS configuration or secrets-manager integration (SEC-03/04) | Do not expose the system beyond a development machine                           | [#17](https://github.com/Ovotron-net/osint-poi/issues/17) |
| No rate limiting on the API                                                           | A public deployment needs it at the reverse proxy                               | [#17](https://github.com/Ovotron-net/osint-poi/issues/17) |
| The connection to Temporal uses neither TLS nor authentication                        | Keep Temporal on a private network                                              | [#17](https://github.com/Ovotron-net/osint-poi/issues/17) |
| Refused requests (401 and 403) are not audit events                                   | They are visible only in the API's logs                                         | no issue yet                                              |
| Tokens are not checked for revocation                                                 | A removed user keeps access until the token expires, 5 minutes in the dev realm | no issue yet                                              |
| No retention or purge of any data (SEC-06)                                            | The audit log only grows                                                        | [#20](https://github.com/Ovotron-net/osint-poi/issues/20) |

## Reporting a vulnerability

Please do not open a public issue. Use **Report a vulnerability** on the repository's [Security tab](https://github.com/Ovotron-net/osint-poi/security) if it is offered, or contact a maintainer privately.
