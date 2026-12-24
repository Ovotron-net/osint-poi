"""Temporal worker: task queue, worker construction and the process entry point."""

import asyncio
import logging

from temporalio.client import Client
from temporalio.worker import Worker
from temporalio.worker.workflow_sandbox import SandboxedWorkflowRunner, SandboxRestrictions

from osint_poi.audit import AuditRelay, sink_from_settings
from osint_poi.orchestration._ping import PingWorkflow, ping
from osint_poi.settings import Settings

TASK_QUEUE = "osint-poi"

logger = logging.getLogger(__name__)


# Imported by this package but never used inside workflow code, so the sandbox
# need not re-import (and restrict) them for every workflow run.
_SANDBOX_PASSTHROUGH = ("osint_poi.audit",)


def build_worker(client: Client) -> Worker:
    return Worker(
        client,
        task_queue=TASK_QUEUE,
        workflows=[PingWorkflow],
        activities=[ping],
        workflow_runner=SandboxedWorkflowRunner(
            restrictions=SandboxRestrictions.default.with_passthrough_modules(*_SANDBOX_PASSTHROUGH)
        ),
    )


def build_audit_relay(settings: Settings) -> AuditRelay:
    """Forwards audit events to the configured sink (SEC-05). Raises if misconfigured."""
    return AuditRelay(
        settings.database_url.get_secret_value(),
        sink_from_settings(settings),
        batch_size=settings.audit_relay_batch_size,
        interval_seconds=settings.audit_relay_interval_seconds,
    )


async def run() -> None:
    settings = Settings()
    # Built first, so a misconfigured sink stops the process at start-up.
    relay = build_audit_relay(settings)
    client = await Client.connect(settings.temporal_address)
    logger.info("worker polling task queue %r on %s", TASK_QUEUE, settings.temporal_address)
    logger.info("forwarding audit events to the %s sink", settings.audit_sink)
    # The relay retries its own failures; if the worker stops, so does it.
    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(build_worker(client).run())
        tasks.create_task(relay.run_forever())


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())
