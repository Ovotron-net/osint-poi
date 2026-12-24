"""Runtime settings, read from OSINT_* environment variables.

Defaults match the dev-only credentials in compose.yaml. Real deployments
inject every value from a secrets manager (SEC-04).
"""

from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OSINT_", extra="ignore")

    database_url: SecretStr = SecretStr("postgresql://osint_api:osint-dev-api@127.0.0.1:5432/osint")
    """The application's login: a member of the least-privilege `osint_app` role (SEC-05)."""
    migrations_database_url: SecretStr = SecretStr(
        "postgresql://osint:osint-dev@127.0.0.1:5432/osint"
    )
    """The schema owner's login, used only to run migrations."""
    temporal_address: str = "127.0.0.1:7233"
    redis_url: SecretStr = SecretStr("redis://127.0.0.1:6379/0")
    s3_endpoint_url: str = "http://127.0.0.1:9000"
    s3_access_key: str = "osint-dev"
    s3_secret_key: SecretStr = SecretStr("osint-dev-secret")
    readiness_timeout_seconds: float = 3.0
    oidc_issuer: str = "http://127.0.0.1:8180/realms/osint-poi"
    """OIDC issuer URL; signing keys are found through its discovery document (ADR-0007)."""
    oidc_audience: str = "osint-poi-api"
    """Required `aud` of access tokens sent to the API."""
    oidc_mfa_amr: list[str] = ["otp", "hwk", "mfa"]
    """A token must list at least one of these `amr` methods to prove MFA (SEC-01)."""
    oidc_roles_claim: str = "groups"
    """Token claim holding the identity provider's group names."""
    oidc_role_mapping: dict[str, str] = {
        "analysts": "analyst",
        "reviewers": "reviewer_lead",
        "auditors": "auditor_dpo",
        "admins": "admin",
    }
    """Group name to role. Env: OSINT_OIDC_ROLE_MAPPING as JSON, e.g. {"g-osint": "analyst"}."""
    cors_allowed_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    """Origins of the static SPA (ADR-0005). Env: OSINT_CORS_ALLOWED_ORIGINS as a JSON list."""
    audit_sink: Literal["json-log", "webhook"] = "json-log"
    """Where the worker forwards audit events (SEC-05): JSON lines on stdout, or a webhook."""
    audit_webhook_url: SecretStr | None = None
    """The SIEM's HTTP(S) endpoint, when audit_sink is "webhook". Secret: it may hold a token."""
    audit_webhook_secret: SecretStr | None = None
    """Key for the HMAC-SHA256 signature on each webhook delivery. Never logged."""
    audit_relay_batch_size: int = 100
    audit_relay_interval_seconds: float = 1.0
    """How often the relay looks for new events when it has caught up."""
