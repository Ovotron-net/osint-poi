"""Ping workflow, activity and API endpoint on Temporal's test environment (ADR-0001)."""

import uuid
from collections.abc import AsyncIterator

import httpx2
import pytest
from temporalio.testing import ActivityEnvironment, WorkflowEnvironment
from temporalio.worker import Worker

from osint_poi.app import create_app
from osint_poi.orchestration import TASK_QUEUE, PingWorkflow, build_worker, ping
from osint_poi.settings import Settings
from tests.audit_helpers import RecordingAuditLog
from tests.auth_helpers import FakeIdentityProvider

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def env() -> AsyncIterator[WorkflowEnvironment]:
    async with await WorkflowEnvironment.start_time_skipping() as env:
        yield env


@pytest.fixture
async def worker(env: WorkflowEnvironment) -> AsyncIterator[Worker]:
    async with build_worker(env.client) as worker:
        yield worker


async def test_ping_activity_answers_pong() -> None:
    result = await ActivityEnvironment().run(ping, "hello")

    assert result == "pong: hello"


async def test_ping_workflow_returns_activity_result(
    env: WorkflowEnvironment, worker: Worker
) -> None:
    result = await env.client.execute_workflow(
        PingWorkflow.run, "hello", id=f"ping-{uuid.uuid4()}", task_queue=TASK_QUEUE
    )

    assert result == "pong: hello"


async def test_ping_endpoint_starts_workflow_and_returns_result(
    env: WorkflowEnvironment, worker: Worker
) -> None:
    idp = FakeIdentityProvider()
    audit = RecordingAuditLog()
    app = create_app(
        settings=Settings(),
        checks={},
        temporal_client=env.client,
        token_verifier=idp.verifier(),
        audit_log=audit,
    )
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.post(
            "/orchestration/ping",
            json={"message": "hello"},
            headers=idp.headers(groups=["admins"]),
        )

    assert response.status_code == 200
    body = response.json()
    assert body["result"] == "pong: hello"
    assert body["workflow_id"].startswith("ping-")
    # SEC-05: the dispatch was audited with the caller and their address.
    [event] = audit.events
    assert event.action == "system.ping"
    assert event.actor_id == "user-123"
    assert event.ip_address == "127.0.0.1"
    assert event.details == {"workflow_id": body["workflow_id"]}


class _TemporalThatMustNotBeCalled:
    async def execute_workflow(self, *args: object, **kwargs: object) -> str:
        raise AssertionError("the ping was dispatched without an audit event")


async def test_ping_is_not_dispatched_when_the_audit_log_is_down() -> None:
    idp = FakeIdentityProvider()
    app = create_app(
        settings=Settings(),
        checks={},
        temporal_client=_TemporalThatMustNotBeCalled(),  # type: ignore[arg-type]
        token_verifier=idp.verifier(),
        audit_log=RecordingAuditLog(fail=True),
    )
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.post(
            "/orchestration/ping", json={"message": "x"}, headers=idp.headers(groups=["admins"])
        )

    assert response.status_code == 503
    assert response.json() == {"detail": "Audit log unavailable"}


async def test_a_refused_ping_writes_no_dispatch_event() -> None:
    idp = FakeIdentityProvider()
    audit = RecordingAuditLog()
    app = create_app(
        settings=Settings(),
        checks={},
        temporal_client=_TemporalThatMustNotBeCalled(),  # type: ignore[arg-type]
        token_verifier=idp.verifier(),
        audit_log=audit,
    )
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.post(
            "/orchestration/ping", json={"message": "x"}, headers=idp.headers()
        )

    assert response.status_code == 403
    assert audit.events == []
