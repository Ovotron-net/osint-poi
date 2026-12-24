"""FastAPI application factory."""

import uuid
from collections.abc import Mapping
from datetime import timedelta
from typing import Literal

from fastapi import FastAPI, HTTPException, Response, status
from pydantic import BaseModel, Field
from temporalio.client import Client, WorkflowFailureError

from osint_poi.dependency_checks import build_checks
from osint_poi.orchestration.client import TemporalClientProvider
from osint_poi.orchestration.ping import PingWorkflow
from osint_poi.orchestration.worker import TASK_QUEUE
from osint_poi.readiness import Check, Readiness, check_readiness
from osint_poi.settings import Settings

PING_EXECUTION_TIMEOUT = timedelta(seconds=30)


class Health(BaseModel):
    status: Literal["ok"]


class PingRequest(BaseModel):
    message: str = Field(min_length=1, max_length=200)


class PingResponse(BaseModel):
    workflow_id: str
    result: str


def create_app(
    settings: Settings | None = None,
    checks: Mapping[str, Check] | None = None,
    temporal_client: Client | None = None,
) -> FastAPI:
    settings = settings or Settings()
    readiness_checks = build_checks(settings) if checks is None else checks
    temporal = TemporalClientProvider(settings.temporal_address, temporal_client)

    app = FastAPI(title="osint-poi")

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

    @app.post("/orchestration/ping")
    async def ping(request: PingRequest) -> PingResponse:
        """Run the ping workflow and return its result (ADR-0001 wiring check)."""
        try:
            client = await temporal.get()
        except RuntimeError as exc:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "Temporal unreachable"
            ) from exc
        workflow_id = f"ping-{uuid.uuid4()}"
        try:
            result = await client.execute_workflow(
                PingWorkflow.run,
                request.message,
                id=workflow_id,
                task_queue=TASK_QUEUE,
                execution_timeout=PING_EXECUTION_TIMEOUT,
            )
        except WorkflowFailureError as exc:
            raise HTTPException(
                status.HTTP_504_GATEWAY_TIMEOUT,
                f"workflow {workflow_id} did not complete; is the worker running?",
            ) from exc
        return PingResponse(workflow_id=workflow_id, result=result)

    return app
