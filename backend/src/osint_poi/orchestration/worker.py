"""Temporal worker process: ``uv run python -m osint_poi.orchestration.worker``."""

import asyncio
import logging

from temporalio.client import Client
from temporalio.worker import Worker

from osint_poi.orchestration.ping import PingWorkflow, ping
from osint_poi.settings import Settings

TASK_QUEUE = "osint-poi"

logger = logging.getLogger(__name__)


def build_worker(client: Client) -> Worker:
    return Worker(client, task_queue=TASK_QUEUE, workflows=[PingWorkflow], activities=[ping])


async def run() -> None:
    settings = Settings()
    client = await Client.connect(settings.temporal_address)
    logger.info("worker polling task queue %r on %s", TASK_QUEUE, settings.temporal_address)
    await build_worker(client).run()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())


if __name__ == "__main__":
    main()
