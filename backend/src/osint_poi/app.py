"""FastAPI application factory."""

from collections.abc import Mapping
from typing import Literal

from fastapi import FastAPI, Response, status
from pydantic import BaseModel

from osint_poi.dependency_checks import build_checks
from osint_poi.readiness import Check, Readiness, check_readiness
from osint_poi.settings import Settings


class Health(BaseModel):
    status: Literal["ok"]


def create_app(
    settings: Settings | None = None, checks: Mapping[str, Check] | None = None
) -> FastAPI:
    settings = settings or Settings()
    readiness_checks = build_checks(settings) if checks is None else checks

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

    return app
