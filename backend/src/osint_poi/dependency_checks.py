"""Real readiness checks for the backing services in compose.yaml."""

import asyncio
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import boto3
import psycopg
import redis.asyncio as aioredis
from botocore.config import Config
from temporalio.client import Client

from osint_poi.identity import fetch_discovery_document
from osint_poi.readiness import Check
from osint_poi.settings import Settings


class DependencyUnavailableError(RuntimeError):
    """The service answered, but is not in a usable state."""


@contextmanager
def _query_deadline(conn: psycopg.Connection[Any], seconds: float) -> Iterator[None]:
    """Fail whatever `conn` is waiting for once `seconds` have passed.

    A server-side statement_timeout cannot help when the server or the network
    stalls, and psycopg has no client-side one. Shutting the socket down makes
    the blocked read return, so psycopg raises OperationalError.
    """

    def shut_down() -> None:
        try:
            borrowed = socket.socket(fileno=conn.fileno())
        except (OSError, psycopg.Error):
            return  # already closed
        try:
            borrowed.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass  # already disconnected
        finally:
            borrowed.detach()  # psycopg still owns the descriptor

    timer = threading.Timer(max(0.0, seconds), shut_down)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        # Joined, so it can never touch a descriptor that was closed and reused.
        timer.cancel()
        timer.join()


def build_checks(settings: Settings) -> dict[str, Check]:
    timeout = settings.readiness_timeout_seconds

    async def postgres() -> None:
        # Sync driver in a thread: psycopg's async mode needs a selector
        # event loop, which uvicorn does not use on Windows.
        def probe() -> None:
            # The readiness timeout abandons this thread but cannot stop it, so
            # the probe bounds itself: polls must not pile up blocked threads.
            deadline = time.monotonic() + timeout
            url = settings.database_url.get_secret_value()
            # Autocommit: a single round trip, with no COMMIT to wait for.
            with (
                psycopg.connect(url, connect_timeout=max(1, int(timeout)), autocommit=True) as conn,
                _query_deadline(conn, deadline - time.monotonic()),
            ):
                row = conn.execute(
                    "SELECT 1 FROM pg_available_extensions WHERE name = 'age'"
                ).fetchone()
            if row is None:
                raise DependencyUnavailableError("Apache AGE extension is not available")

        await asyncio.to_thread(probe)

    async def temporal() -> None:
        client = await Client.connect(settings.temporal_address)
        if not await client.service_client.check_health():
            raise DependencyUnavailableError("Temporal reports unhealthy")

    async def redis() -> None:
        client = aioredis.from_url(
            settings.redis_url.get_secret_value(), socket_connect_timeout=timeout
        )
        try:
            await client.ping()
        finally:
            await client.aclose()

    async def object_store() -> None:
        def probe() -> None:
            s3 = boto3.client(
                "s3",
                endpoint_url=settings.s3_endpoint_url,
                aws_access_key_id=settings.s3_access_key,
                aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
                region_name="us-east-1",
                config=Config(
                    connect_timeout=timeout, read_timeout=timeout, retries={"max_attempts": 1}
                ),
            )
            s3.list_buckets()

        await asyncio.to_thread(probe)

    async def identity_provider() -> None:
        await asyncio.to_thread(fetch_discovery_document, settings.oidc_issuer, timeout)

    return {
        "postgres": postgres,
        "temporal": temporal,
        "redis": redis,
        "object_store": object_store,
        "identity_provider": identity_provider,
    }
