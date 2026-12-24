"""Ping end to end on the compose Temporal server, including the Temporal UI."""

import json
import urllib.request
from collections.abc import AsyncIterator

import httpx2
import jwt
import psycopg
import pytest
from temporalio.client import Client
from temporalio.worker import Worker

from osint_poi.app import create_app
from osint_poi.orchestration import build_worker
from osint_poi.settings import Settings
from tests.auth_helpers import keycloak_token

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

TEMPORAL_UI = "http://127.0.0.1:8233"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def client() -> Client:
    return await Client.connect(Settings().temporal_address)


@pytest.fixture
async def worker(client: Client) -> AsyncIterator[Worker]:
    async with build_worker(client) as worker:
        yield worker


async def test_ping_runs_on_compose_temporal_and_shows_in_ui(
    client: Client, worker: Worker
) -> None:
    # Real token from the compose Keycloak, verified against its published keys.
    token = keycloak_token("admin")
    app = create_app(checks={})
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.post(
            "/orchestration/ping",
            json={"message": "compose"},
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["result"] == "pong: compose"

    # The Temporal UI's own API is what the browser renders the run from.
    url = f"{TEMPORAL_UI}/api/v1/namespaces/default/workflows/{body['workflow_id']}"
    with urllib.request.urlopen(url, timeout=10) as ui:  # noqa: S310 (fixed local URL)
        run = json.load(ui)
    assert run["workflowExecutionInfo"]["status"] == "WORKFLOW_EXECUTION_STATUS_COMPLETED"

    # SEC-05: the dispatch is in the audit log, read back with the app's own login.
    caller = jwt.decode(token, options={"verify_signature": False})["sub"]
    with psycopg.connect(Settings().database_url.get_secret_value()) as conn:
        rows = conn.execute(
            "SELECT actor_id, action, host(ip_address) FROM audit_events"
            " WHERE details->>'workflow_id' = %s",
            (body["workflow_id"],),
        ).fetchall()
    assert rows == [(caller, "system.ping", "127.0.0.1")]
