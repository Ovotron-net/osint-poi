"""Audit sinks and the relay loop, without a database (#41, SEC-05)."""

import hashlib
import hmac
import io
import json
import logging
import threading
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from pydantic import SecretStr

from osint_poi.audit import (
    AuditEvent,
    AuditRelay,
    JsonLogSink,
    SinkError,
    WebhookSink,
    sink_from_settings,
)
from osint_poi.settings import Settings

SECRET = "s3cret-signing-key"  # noqa: S105 - test value
CASE = uuid.UUID("7d1f0a52-9c1e-4e7e-9a55-0f7d8d1b2c3e")
EVENTS = [
    AuditEvent(
        seq=7,
        occurred_at=datetime(2026, 12, 25, 9, 30, tzinfo=UTC),
        actor_id="alice",
        action="system.ping",
        case_id=CASE,
        ip_address="10.0.0.7",
        details={"workflow_id": "ping-1"},
    ),
    AuditEvent(
        seq=8,
        occurred_at=datetime(2026, 12, 25, 9, 31, tzinfo=UTC),
        actor_id="bob",
        action="audit.read",
        case_id=None,
        ip_address=None,
    ),
]
EVENTS_JSON = [
    {
        "seq": 7,
        "occurred_at": "2026-12-25T09:30:00+00:00",
        "actor_id": "alice",
        "action": "system.ping",
        "case_id": str(CASE),
        "ip_address": "10.0.0.7",
        "details": {"workflow_id": "ping-1"},
    },
    {
        "seq": 8,
        "occurred_at": "2026-12-25T09:31:00+00:00",
        "actor_id": "bob",
        "action": "audit.read",
        "case_id": None,
        "ip_address": None,
        "details": {},
    },
]


# --- JSON log sink ---


def test_json_log_sink_writes_one_json_line_per_event() -> None:
    stream = io.StringIO()

    JsonLogSink(stream).deliver(EVENTS)

    lines = stream.getvalue().splitlines()
    assert [json.loads(line) for line in lines] == [
        {"type": "audit_event", **event} for event in EVENTS_JSON
    ]


# --- Webhook sink, against a local HTTP server ---


class Receiver(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), ReceiverHandler)
        self.requests: list[tuple[str, dict[str, str], bytes]] = []
        self.status = 204
        self.location: str | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class ReceiverHandler(BaseHTTPRequestHandler):
    server: Receiver

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        # Header names are case-insensitive; compare them in lower case.
        headers = {name.lower(): value for name, value in self.headers.items()}
        self.server.requests.append((self.path, headers, body))
        self.send_response(self.server.status)
        if self.server.location:
            self.send_header("Location", self.server.location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_POST

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def receiver() -> Iterator[Receiver]:
    server = Receiver()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def test_webhook_posts_a_signed_batch(receiver: Receiver) -> None:
    WebhookSink(f"{receiver.url}/siem/hook?token=abc", SecretStr(SECRET)).deliver(EVENTS)

    ((path, headers, body),) = receiver.requests
    assert path == "/siem/hook?token=abc"
    assert headers["content-type"] == "application/json"
    assert json.loads(body) == {"events": EVENTS_JSON}
    expected = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert headers["x-osint-poi-signature"] == f"sha256={expected}"
    # Receivers deduplicate on seq: delivery is at-least-once.
    assert headers["x-osint-poi-delivery"] == "7-8"


@pytest.mark.parametrize("status", [400, 401, 500, 503])
def test_webhook_refusal_is_a_sink_error(receiver: Receiver, status: int) -> None:
    receiver.status = status

    with pytest.raises(SinkError, match=f"HTTP {status}"):
        WebhookSink(receiver.url, SecretStr(SECRET)).deliver(EVENTS)


def test_webhook_does_not_follow_redirects(receiver: Receiver) -> None:
    # A redirect would turn the POST into a GET elsewhere that might answer 200.
    receiver.status = 302
    receiver.location = f"{receiver.url}/elsewhere"

    with pytest.raises(SinkError, match="HTTP 302"):
        WebhookSink(receiver.url, SecretStr(SECRET)).deliver(EVENTS)
    assert [path for path, _, _ in receiver.requests] == ["/"]


def test_webhook_unreachable_is_a_sink_error() -> None:
    sink = WebhookSink("http://127.0.0.1:1/hook", SecretStr(SECRET), timeout_seconds=2)

    with pytest.raises(SinkError, match="unreachable"):
        sink.deliver(EVENTS)


def test_webhook_errors_and_repr_hide_the_secret_and_the_url_path(receiver: Receiver) -> None:
    receiver.status = 500
    sink = WebhookSink(f"{receiver.url}/hook/t0ken-in-path?key=t0ken-in-query", SecretStr(SECRET))

    with pytest.raises(SinkError) as raised:
        sink.deliver(EVENTS)

    for text in (str(raised.value), repr(sink)):
        assert SECRET not in text
        assert "t0ken" not in text
    assert raised.value.__cause__ is None
    assert "127.0.0.1" in repr(sink)


@pytest.mark.parametrize("url", ["ftp://siem.test/", "file:///etc/passwd", "siem.test/hook"])
def test_webhook_needs_an_http_url(url: str) -> None:
    with pytest.raises(ValueError, match="http"):
        WebhookSink(url, SecretStr(SECRET))


# --- Choosing a sink from settings ---


def test_the_default_sink_is_the_json_log() -> None:
    assert isinstance(sink_from_settings(Settings()), JsonLogSink)


def test_the_webhook_sink_is_chosen_by_settings() -> None:
    settings = Settings.model_validate(
        {
            "audit_sink": "webhook",
            "audit_webhook_url": "https://siem.test/hook",
            "audit_webhook_secret": SECRET,
        }
    )

    sink = sink_from_settings(settings)

    assert isinstance(sink, WebhookSink)
    assert sink.name == "webhook"


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({}, id="nothing"),
        pytest.param({"audit_webhook_url": "https://siem.test/hook"}, id="no-secret"),
        pytest.param({"audit_webhook_secret": SECRET}, id="no-url"),
    ],
)
def test_the_webhook_sink_needs_a_url_and_a_secret(overrides: dict[str, object]) -> None:
    settings = Settings.model_validate({"audit_sink": "webhook", **overrides})

    with pytest.raises(ValueError, match="OSINT_AUDIT_WEBHOOK"):
        sink_from_settings(settings)


def test_an_unknown_sink_is_rejected_by_settings() -> None:
    with pytest.raises(ValueError, match="audit_sink"):
        Settings.model_validate({"audit_sink": "syslog"})


# --- The relay loop ---


class ScriptedRelay(AuditRelay):
    """Plays back delivery outcomes: an int is a batch size, an exception a failure."""

    def __init__(self, outcomes: list[int | Exception], sleeps: list[float]) -> None:
        async def sleep(seconds: float) -> None:
            sleeps.append(seconds)
            if not self._outcomes:
                raise StopLoop

        super().__init__(
            "postgresql://unused",
            JsonLogSink(io.StringIO()),
            batch_size=100,
            interval_seconds=1.0,
            max_backoff_seconds=5.0,
            sleep=sleep,
        )
        self._outcomes = outcomes

    def deliver_batch(self) -> int:
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class StopLoop(Exception):
    pass


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_the_relay_backs_off_on_failure_and_drains_full_batches_at_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    sleeps: list[float] = []
    outcomes: list[int | Exception] = [
        SinkError("down"),
        SinkError("down"),
        SinkError("down"),
        SinkError("down"),
        100,  # a full batch: more may be waiting, go again at once
        3,
    ]
    relay = ScriptedRelay(outcomes, sleeps)

    with caplog.at_level(logging.INFO), pytest.raises(StopLoop):
        await relay.run_forever()

    assert sleeps == [1.0, 2.0, 4.0, 5.0, 1.0]
    assert "audit delivery to json-log failed: down" in caplog.text
    assert "audit delivery to json-log resumed" in caplog.text


@pytest.mark.anyio
async def test_the_relay_survives_unexpected_errors() -> None:
    sleeps: list[float] = []
    relay = ScriptedRelay([RuntimeError("database gone"), 0], sleeps)

    with pytest.raises(StopLoop):
        await relay.run_forever()

    assert sleeps == [1.0, 1.0]


@pytest.mark.anyio
async def test_a_malformed_database_url_does_not_leak_its_password(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def stop(_: float) -> None:
        raise StopLoop

    # No colon after the scheme: libpq quotes the whole string back (SEC-04).
    relay = AuditRelay("postgres//osint:hunter2@h/db", JsonLogSink(io.StringIO()), sleep=stop)

    with pytest.raises(StopLoop):
        await relay.run_forever()

    assert "audit delivery to json-log failed: ProgrammingError" in caplog.text
    assert "hunter2" not in caplog.text


def test_batch_size_must_be_positive() -> None:
    with pytest.raises(ValueError, match="batch_size"):
        AuditRelay("postgresql://unused", JsonLogSink(io.StringIO()), batch_size=0)
