# Temporal for collection orchestration

Collection runs are multi-hop pivot DAGs that must survive worker crashes, pause for Reviewer/Lead approval before Hop 3+ (TR-ING-02), retry with backoff (TR-ING-03), and time out per task at 30 s while still yielding partial results (spec §6). We use Temporal: durable workflows, signals for approval waits, and per-activity retry and timeout policies give us these directly.

## Considered Options

- **Celery + Redis/RabbitMQ**: simpler and familiar, but DAG fan-out, durable approval pauses and partial-result aggregation would all be hand-built on top of a task queue.
