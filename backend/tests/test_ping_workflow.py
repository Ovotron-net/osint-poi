"""Ping workflow, activity and API endpoint on Temporal's test environment (ADR-0001)."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta

import httpx2
import pytest
from temporalio.service import RPCError, RPCStatusCode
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


class _BrokenTemporal:
    """A client that connected earlier; `failure` is what starting a workflow does now."""

    def __init__(self, failure: Exception | None) -> None:
        self._failure = failure

    async def execute_workflow(self, *args: object, **kwargs: object) -> str:
        if self._failure:
            raise self._failure
        await asyncio.sleep(30)
        raise AssertionError("the request outlived its deadline")


async def _ping_with(client: _BrokenTemporal | None) -> httpx2.Response:
    idp = FakeIdentityProvider()
    app = create_app(
        settings=Settings(),
        checks={},
        temporal_client=client,  # type: ignore[arg-type]
        token_verifier=idp.verifier(),
        audit_log=RecordingAuditLog(),
    )
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as http:
        return await http.post(
            "/orchestration/ping", json={"message": "x"}, headers=idp.headers(groups=["admins"])
        )


@pytest.mark.parametrize(
    ("rpc_status", "expected"),
    [(RPCStatusCode.UNAVAILABLE, 503), (RPCStatusCode.DEADLINE_EXCEEDED, 504)],
)
async def test_ping_reports_a_temporal_that_went_away_after_connecting(
    rpc_status: RPCStatusCode, expected: int
) -> None:
    response = await _ping_with(_BrokenTemporal(RPCError("gone", rpc_status, b"")))

    assert response.status_code == expected


async def test_ping_answers_504_when_temporal_stops_responding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("osint_poi.app.PING_EXECUTION_TIMEOUT", timedelta(seconds=0.1))

    response = await _ping_with(_BrokenTemporal(None))

    assert response.status_code == 504


async def test_ping_answers_504_when_connecting_to_temporal_stalls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def stall(address: str) -> None:
        await asyncio.sleep(30)

    monkeypatch.setattr("osint_poi.app.PING_EXECUTION_TIMEOUT", timedelta(seconds=0.1))
    monkeypatch.setattr("temporalio.client.Client.connect", stall)

    response = await _ping_with(None)

    assert response.status_code == 504
