"""Where audit events are forwarded: an external SIEM or log pipeline (SEC-05).

A sink receives batches in sequence order and either accepts a batch or raises
SinkError; the relay advances its cursor only after acceptance, so a sink may
see a batch more than once and should deduplicate on `seq`. Vendor-specific
sinks come with the Machine exports & SIEM epic (#21).
"""

import hashlib
import hmac
import json
import sys
import urllib.error
import urllib.request
from collections.abc import Sequence
from typing import Protocol, TextIO
from urllib.parse import urlsplit

from pydantic import SecretStr

from osint_poi.audit._log import AuditEvent
from osint_poi.settings import Settings


class SinkError(RuntimeError):
    """The sink did not accept the batch; it will be offered again.

    Messages never carry secrets or the sink's full address.
    """


class AuditSink(Protocol):
    name: str
    """Identifies the sink's delivery cursor: a new name starts from the first event."""

    def deliver(self, events: Sequence[AuditEvent]) -> None:
        """Accept the batch, or raise SinkError."""


def event_json(event: AuditEvent) -> dict[str, object]:
    return {
        "seq": event.seq,
        "occurred_at": event.occurred_at.isoformat(),
        "actor_id": event.actor_id,
        "action": event.action,
        "case_id": str(event.case_id) if event.case_id else None,
        "ip_address": event.ip_address,
        "details": dict(event.details),
    }


class JsonLogSink:
    """One JSON object per line on stdout, for a log collector to ship to the SIEM."""

    name = "json-log"

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream

    def deliver(self, events: Sequence[AuditEvent]) -> None:
        stream = self._stream or sys.stdout
        for event in events:
            stream.write(json.dumps({"type": "audit_event", **event_json(event)}) + "\n")
        stream.flush()


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    # Following a redirect would turn the POST into a GET to another address,
    # whose 200 would wrongly count as delivery.
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirects)


class WebhookSink:
    """POSTs each batch as JSON, signed with HMAC-SHA256, to the SIEM's endpoint.

    Body: ``{"events": [...]}``. Headers: ``X-OSINT-POI-Signature:
    sha256=<hex HMAC of the body>`` and ``X-OSINT-POI-Delivery: <first>-<last>``
    (the batch's seq range). Any 2xx answer accepts the batch.
    """

    name = "webhook"

    def __init__(self, url: str, secret: SecretStr, *, timeout_seconds: float = 10.0) -> None:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("the audit webhook URL must be an http(s) URL")
        self._url = url
        if not secret.get_secret_value():
            raise ValueError("the audit webhook secret must not be empty")
        self._secret = secret
        self._timeout = timeout_seconds
        # Only this goes into messages: the path or query may hold a token.
        self._where = f"{parts.scheme}://{parts.hostname}" + (
            f":{parts.port}" if parts.port else ""
        )

    def __repr__(self) -> str:
        return f"WebhookSink({self._where})"

    def deliver(self, events: Sequence[AuditEvent]) -> None:
        body = json.dumps({"events": [event_json(event) for event in events]}).encode()
        signature = hmac.new(self._secret.get_secret_value().encode(), body, hashlib.sha256)
        request = urllib.request.Request(  # noqa: S310 - scheme checked in __init__
            self._url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-OSINT-POI-Signature": f"sha256={signature.hexdigest()}",
                "X-OSINT-POI-Delivery": f"{events[0].seq}-{events[-1].seq}",
            },
        )
        # `from None` throughout: the underlying errors may quote the full URL.
        try:
            with _OPENER.open(request, timeout=self._timeout) as response:
                status = response.status
        except urllib.error.HTTPError as exc:
            status = exc.code
            exc.close()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = type(getattr(exc, "reason", exc)).__name__
            raise SinkError(f"webhook at {self._where} unreachable ({reason})") from None
        if not 200 <= status < 300:
            raise SinkError(f"webhook at {self._where} answered HTTP {status}") from None


def sink_from_settings(settings: Settings) -> AuditSink:
    """The sink named by OSINT_AUDIT_SINK. Raises ValueError if it is misconfigured."""
    if settings.audit_sink == "json-log":
        return JsonLogSink()
    if settings.audit_webhook_url is None or settings.audit_webhook_secret is None:
        raise ValueError(
            "OSINT_AUDIT_SINK=webhook needs OSINT_AUDIT_WEBHOOK_URL and OSINT_AUDIT_WEBHOOK_SECRET"
        )
    return WebhookSink(settings.audit_webhook_url.get_secret_value(), settings.audit_webhook_secret)
