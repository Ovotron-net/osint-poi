"""Readiness: probe every backing dependency concurrently, each with a timeout."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Literal

from pydantic import BaseModel

logger = logging.getLogger(__name__)

Check = Callable[[], Awaitable[None]]
"""Completes when the dependency is reachable and usable; raises otherwise."""


class DependencyStatus(BaseModel):
    status: Literal["up", "down"]
    latency_ms: float
    error: str | None = None


class Readiness(BaseModel):
    status: Literal["ready", "not_ready"]
    dependencies: dict[str, DependencyStatus]


async def _probe(name: str, check: Check, timeout: float) -> DependencyStatus:
    started = time.perf_counter()
    error: str | None = None
    try:
        await asyncio.wait_for(check(), timeout)
    except TimeoutError:
        error = "timeout"
    except Exception as exc:
        # Only the exception type is reported or logged: messages and tracebacks
        # can carry connection strings or credentials (SEC-04).
        error = type(exc).__name__
        logger.warning("readiness check %r failed: %s", name, error)
    latency_ms = round((time.perf_counter() - started) * 1000, 1)
    return DependencyStatus(status="down" if error else "up", latency_ms=latency_ms, error=error)


async def check_readiness(checks: Mapping[str, Check], timeout: float) -> Readiness:
    names = list(checks)
    results = await asyncio.gather(*(_probe(n, checks[n], timeout) for n in names))
    dependencies = dict(zip(names, results, strict=True))
    ready = all(d.status == "up" for d in dependencies.values())
    return Readiness(status="ready" if ready else "not_ready", dependencies=dependencies)
