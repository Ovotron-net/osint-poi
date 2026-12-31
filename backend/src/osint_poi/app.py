"""FastAPI application factory."""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import AwareDatetime, BaseModel, Field
from temporalio.client import Client, WorkflowFailureError
from temporalio.service import RPCError, RPCStatusCode

from osint_poi.audit import (
    MAX_PAGE_SIZE,
    AuditAction,
    AuditEvent,
    AuditLog,
    AuditQuery,
    AuditReadError,
    AuditWriteError,
)
from osint_poi.dependency_checks import build_checks
from osint_poi.identity import (
    AuthenticationError,
    MfaRequiredError,
    OidcDiscoveryKeyResolver,
    Permission,
    PermissionDeniedError,
    Principal,
    TokenVerifier,
    authorize,
    parse_role_mapping,
)
from osint_poi.orchestration import TASK_QUEUE, PingWorkflow, TemporalClientProvider
from osint_poi.readiness import Check, Readiness, check_readiness
from osint_poi.settings import Settings

PING_EXECUTION_TIMEOUT = timedelta(seconds=30)
"""Limits the workflow on Temporal's side, and how long a request waits for Temporal."""

logger = logging.getLogger(__name__)


class Health(BaseModel):
    status: Literal["ok"]


class Me(BaseModel):
    subject: str
    username: str | None
    name: str | None
    email: str | None
    roles: list[str]
    permissions: list[str]


class PingRequest(BaseModel):
    message: str = Field(min_length=1, max_length=200)


class PingResponse(BaseModel):
    workflow_id: str
    result: str


class AuditEventOut(BaseModel):
    seq: int
    occurred_at: datetime
    actor_id: str
    action: str
    case_id: uuid.UUID | None
    ip_address: str | None
    details: dict[str, object]

    @classmethod
    def of(cls, event: AuditEvent) -> "AuditEventOut":
        return cls(
            seq=event.seq,
            occurred_at=event.occurred_at,
            actor_id=event.actor_id,
            action=event.action,
            case_id=event.case_id,
            ip_address=event.ip_address,
            details=dict(event.details),
        )


class AuditEventsPage(BaseModel):
    events: list[AuditEventOut]
    next_before_seq: int | None = Field(
        description="Pass as before_seq for the next, older page; null on the last page."
    )


def client_ip(request: Request) -> str | None:
    """The peer address of the request.

    Behind a reverse proxy, run uvicorn with --proxy-headers and
    --forwarded-allow-ips set to the proxy's address, so this is the client's
    address rather than the proxy's. X-Forwarded-For is never read here: any
    caller could set it.
    """
    return request.client.host if request.client else None


def _cause(error: AuditWriteError | AuditReadError) -> str:
    """The type of the underlying error, for the log.

    Never its message or traceback: libpq quotes a malformed connection string,
    password included (SEC-04).
    """
    return type(error.__cause__ or error).__name__


def create_app(
    settings: Settings | None = None,
    checks: Mapping[str, Check] | None = None,
    temporal_client: Client | None = None,
    token_verifier: TokenVerifier | None = None,
    audit_log: AuditLog | None = None,
) -> FastAPI:
    settings = settings or Settings()
    readiness_checks = build_checks(settings) if checks is None else checks
    temporal = TemporalClientProvider(settings.temporal_address, temporal_client)
    verifier = token_verifier or TokenVerifier(
        issuer=settings.oidc_issuer,
        audience=settings.oidc_audience,
        mfa_amr=settings.oidc_mfa_amr,
        key_resolver=OidcDiscoveryKeyResolver(settings.oidc_issuer),
        roles_claim=settings.oidc_roles_claim,
        role_mapping=parse_role_mapping(settings.oidc_role_mapping),
    )
    audit = audit_log or AuditLog(settings.database_url.get_secret_value())
    bearer = HTTPBearer(auto_error=False)

    async def current_principal(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> Principal:
        """The caller, from a verified bearer token with MFA (SEC-01). 401 otherwise."""
        if credentials is None:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "Invalid or missing bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            return await verifier.verify(credentials.credentials)
        except MfaRequiredError as exc:
            logger.info("rejected bearer token: %s", exc)
            # RFC 9470 step-up challenge: re-authenticate with a second factor.
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "Multi-factor authentication required",
                headers={
                    "WWW-Authenticate": 'Bearer error="insufficient_user_authentication", '
                    'error_description="Multi-factor authentication required"'
                },
            ) from exc
        except AuthenticationError as exc:
            logger.info("rejected bearer token: %s", exc)
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "Invalid or missing bearer token",
                headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
            ) from exc

    CurrentPrincipal = Annotated[Principal, Depends(current_principal)]

    def require(permission: Permission) -> Callable[[Principal], Awaitable[Principal]]:
        """Dependency: the caller, if they hold `permission` (SEC-01). 403 otherwise."""

        async def check(principal: CurrentPrincipal) -> Principal:
            try:
                authorize(principal, permission)
            except PermissionDeniedError as exc:
                raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
            return principal

        return check

    app = FastAPI(title="osint-poi")
    # The SPA is served from its own origin (ADR-0005). Auth uses bearer tokens,
    # not cookies, so credentials mode stays off.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        allow_credentials=False,
    )

    @app.get("/health")
    def health() -> Health:
        """Liveness: the process is up. Does not touch dependencies."""
        return Health(status="ok")

    @app.get("/health/ready", responses={503: {"model": Readiness}})
    async def ready(response: Response) -> Readiness:
        """Readiness: every backing dependency is reachable. 503 otherwise."""
        result = await check_readiness(readiness_checks, settings.readiness_timeout_seconds)
        if result.status != "ready":
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return result

    @app.get("/me", responses={401: {"description": "Missing, invalid or non-MFA token"}})
    async def me(principal: CurrentPrincipal) -> Me:
        """Who the caller is, from their verified token."""
        return Me(
            subject=principal.subject,
            username=principal.username,
            name=principal.name,
            email=principal.email,
            roles=sorted(principal.roles),
            permissions=sorted(principal.permissions),
        )

    @app.post(
        "/orchestration/ping",
        responses={
            401: {"description": "Not authenticated"},
            403: {"description": "Missing system:diagnose"},
            503: {"description": "Temporal or the audit log is unavailable"},
            504: {"description": "The workflow did not complete in time"},
        },
    )
    async def ping(
        request: PingRequest,
        http_request: Request,
        principal: Annotated[Principal, Depends(require(Permission.SYSTEM_DIAGNOSE))],
    ) -> PingResponse:
        """Run the ping workflow and return its result (ADR-0001 wiring check)."""
        # The workflow's execution timeout only counts on the server; this
        # deadline also covers a Temporal that stops answering.
        deadline = asyncio.get_running_loop().time() + PING_EXECUTION_TIMEOUT.total_seconds()
        try:
            async with asyncio.timeout_at(deadline):
                client = await temporal.get()
        except TimeoutError as exc:
            raise HTTPException(
                status.HTTP_504_GATEWAY_TIMEOUT, "Temporal did not answer in time"
            ) from exc
        except RuntimeError as exc:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "Temporal unreachable"
            ) from exc
        workflow_id = f"ping-{uuid.uuid4()}"
        # SEC-05: the dispatch is recorded before it happens, and does not
        # happen if it cannot be recorded.
        try:
            await audit.record(
                actor_id=principal.subject,
                action=AuditAction.SYSTEM_PING,
                ip_address=client_ip(http_request),
                details={"workflow_id": workflow_id},
            )
        except AuditWriteError as exc:
            logger.error("audit write failed (%s); ping not dispatched", _cause(exc))
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "Audit log unavailable"
            ) from exc
        try:
            async with asyncio.timeout_at(deadline):
                result = await client.execute_workflow(
                    PingWorkflow.run,
                    request.message,
                    id=workflow_id,
                    task_queue=TASK_QUEUE,
                    execution_timeout=PING_EXECUTION_TIMEOUT,
                )
        except (WorkflowFailureError, TimeoutError) as exc:
            raise HTTPException(
                status.HTTP_504_GATEWAY_TIMEOUT,
                f"workflow {workflow_id} did not complete; is the worker running?",
            ) from exc
        except RPCError as exc:
            # The cached client outlives the connection: Temporal can go away
            # after temporal.get() has succeeded.
            if exc.status is RPCStatusCode.UNAVAILABLE:
                raise HTTPException(
                    status.HTTP_503_SERVICE_UNAVAILABLE, "Temporal unreachable"
                ) from exc
            if exc.status is RPCStatusCode.DEADLINE_EXCEEDED:
                raise HTTPException(
                    status.HTTP_504_GATEWAY_TIMEOUT, "Temporal did not answer in time"
                ) from exc
            raise
        return PingResponse(workflow_id=workflow_id, result=result)

    @app.get(
        "/audit/events",
        responses={
            401: {"description": "Not authenticated"},
            403: {"description": "Missing audit:read"},
            503: {"description": "The audit log cannot be read, or the read cannot be audited"},
        },
    )
    async def audit_events(
        http_request: Request,
        principal: Annotated[Principal, Depends(require(Permission.AUDIT_READ))],
        # Postgres text cannot hold NUL, so no event could match one.
        actor_id: Annotated[
            str | None, Query(min_length=1, max_length=255, pattern=r"^[^\x00]+$")
        ] = None,
        case_id: uuid.UUID | None = None,
        action: AuditAction | None = None,
        occurred_from: Annotated[AwareDatetime | None, Query(description="Inclusive")] = None,
        occurred_to: Annotated[AwareDatetime | None, Query(description="Exclusive")] = None,
        before_seq: Annotated[int | None, Query(ge=1)] = None,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    ) -> AuditEventsPage:
        """Audit events matching every filter given, newest first (SEC-01, SEC-05).

        Page with before_seq: the cursor stays put while new events arrive.
        """
        if occurred_from and occurred_to and occurred_from >= occurred_to:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "occurred_from must be before occurred_to"
            )
        query = AuditQuery(
            actor_id=actor_id,
            case_id=case_id,
            action=action.value if action else None,
            occurred_from=occurred_from,
            occurred_to=occurred_to,
            before_seq=before_seq,
            limit=limit,
        )
        filters = {
            "actor_id": actor_id,
            "case_id": str(case_id) if case_id else None,
            "action": query.action,
            "occurred_from": occurred_from.isoformat() if occurred_from else None,
            "occurred_to": occurred_to.isoformat() if occurred_to else None,
        }
        details: dict[str, object] = {
            "filters": {name: value for name, value in filters.items() if value is not None},
            "limit": limit,
        }
        if before_seq is not None:
            details["before_seq"] = before_seq
        # SEC-05: reading the log is itself recorded first, and refused if it
        # cannot be. A case filter files the read under that case.
        try:
            await audit.record(
                actor_id=principal.subject,
                action=AuditAction.AUDIT_READ,
                ip_address=client_ip(http_request),
                case_id=case_id,
                details=details,
            )
            page = await audit.search(query)
        except (AuditWriteError, AuditReadError) as exc:
            logger.error("audit log read failed: %s", _cause(exc))
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "Audit log unavailable"
            ) from exc
        return AuditEventsPage(
            events=[AuditEventOut.of(event) for event in page.events],
            next_before_seq=page.next_before_seq,
        )

    @app.get(
        "/audit/actions",
        responses={
            401: {"description": "Not authenticated"},
            403: {"description": "Missing audit:read"},
        },
        dependencies=[Depends(require(Permission.AUDIT_READ))],
    )
    def audit_actions() -> list[str]:
        """Every audited action name, for filtering the log."""
        return sorted(action.value for action in AuditAction)

    return app
