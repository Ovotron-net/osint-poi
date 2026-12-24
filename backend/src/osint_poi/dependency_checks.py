"""Real readiness checks for the backing services in compose.yaml."""

import asyncio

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


def build_checks(settings: Settings) -> dict[str, Check]:
    timeout = settings.readiness_timeout_seconds

    async def postgres() -> None:
        # Sync driver in a thread: psycopg's async mode needs a selector
        # event loop, which uvicorn does not use on Windows.
        def probe() -> None:
            url = settings.database_url.get_secret_value()
            with psycopg.connect(url, connect_timeout=max(1, int(timeout))) as conn:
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
