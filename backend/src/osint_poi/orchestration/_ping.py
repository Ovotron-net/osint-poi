"""Trivial workflow proving the API -> Temporal -> worker wiring end to end."""

from datetime import timedelta

from temporalio import activity, workflow

ACTIVITY_TIMEOUT = timedelta(seconds=30)
"""The spec's default per-task timeout (spec §6, fault isolation)."""


@activity.defn
async def ping(message: str) -> str:
    return f"pong: {message}"


@workflow.defn
class PingWorkflow:
    @workflow.run
    async def run(self, message: str) -> str:
        return await workflow.execute_activity(
            ping, message, start_to_close_timeout=ACTIVITY_TIMEOUT
        )
