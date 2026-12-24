# Keycloak as reference identity provider; the app speaks only OIDC

SEC-01 asks for OIDC or SAML 2.0 SSO with mandatory MFA. The API and the web app implement OIDC only: the web app is a public client using Authorization Code with PKCE (ADR-0005), and the API accepts bearer access tokens whose signature, issuer, audience and expiry it checks against the provider's published keys. Customers whose identity provider only speaks SAML connect it to Keycloak as a brokered identity provider, so SAML never reaches our code. Keycloak (pinned, e.g. `keycloak/keycloak:26.8.4`) is the reference provider: it runs in the local stack and in CI with a dev realm, and it is what air-gapped installs ship, since they cannot reach a customer's cloud IdP. Single-tenant VPC installs may point the API at the customer's own OIDC provider instead.

MFA is enforced twice. The provider requires a second factor at sign-in, and the API rejects any token whose `amr` claim does not list one of the configured second-factor methods (`otp`, `hwk` or `mfa` by default). An API that trusted the provider's configuration alone would accept password-only tokens the moment someone loosened a login flow.

## Considered Options

- **Dex**: lightweight OIDC, but it delegates MFA to upstream providers, so it cannot enforce MFA itself in air-gapped installs.
- **Authentik or ZITADEL**: capable, but less common in the regulated, on-premises estates this product targets.
- **SAML in the app** (for example python3-saml): a second protocol to secure and test, for something Keycloak brokering already covers.

## Consequences

- Keycloak only puts `amr` in tokens when each step of the login flow carries an authentication reference (`pwd`, `otp`) and an AMR protocol mapper is on the client. The dev realm configures this; a customer realm must too, or the API will refuse its tokens.
- The dev realm in `keycloak/osint-poi-realm.json` holds known passwords and TOTP secrets for local use, plus a DEV ONLY password-grant client for tests. It must never be imported into a real deployment.
- Roles are taken from a token claim mapped from the provider's groups (epic #3), not managed in our database.
