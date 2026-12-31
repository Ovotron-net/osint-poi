import asyncio
import logging
import socket
import struct
import threading
import time
from collections.abc import Awaitable, Callable

import psycopg
import pytest
from fastapi.testclient import TestClient

from osint_poi.app import create_app
from osint_poi.dependency_checks import build_checks
from osint_poi.settings import Settings

Check = Callable[[], Awaitable[None]]


async def up() -> None:
    return None


async def down() -> None:
    raise ConnectionRefusedError("postgres://osint:osint-dev@db:5432 refused")


async def hangs() -> None:
    await asyncio.sleep(10)


def client_with(checks: dict[str, Check]) -> TestClient:
    settings = Settings(readiness_timeout_seconds=0.2)
    return TestClient(create_app(settings=settings, checks=checks))


def test_ready_when_every_dependency_is_up() -> None:
    response = client_with({"postgres": up, "redis": up}).get("/health/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["dependencies"]["postgres"]["status"] == "up"
    assert body["dependencies"]["redis"]["status"] == "up"


def test_not_ready_with_503_when_a_dependency_is_down() -> None:
    response = client_with({"postgres": down, "redis": up}).get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["dependencies"]["postgres"]["status"] == "down"
    assert body["dependencies"]["redis"]["status"] == "up"


def test_errors_report_the_exception_type_without_leaking_details() -> None:
    response = client_with({"postgres": down}).get("/health/ready")

    postgres = response.json()["dependencies"]["postgres"]
    assert postgres["error"] == "ConnectionRefusedError"
    assert "osint-dev" not in response.text


def test_a_hanging_dependency_times_out_as_down() -> None:
    response = client_with({"temporal": hangs}).get("/health/ready")

    assert response.status_code == 503
    assert response.json()["dependencies"]["temporal"]["error"] == "timeout"


def test_failures_are_logged_without_leaking_details(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="osint_poi.readiness"):
        client_with({"postgres": down}).get("/health/ready")

    assert "'postgres' failed: ConnectionRefusedError" in caplog.text
    assert "osint-dev" not in caplog.text  # neither the message nor a traceback (SEC-04)


def _postgres_that_stalls_after_login(server: socket.socket, release: threading.Event) -> None:
    """Speaks just enough of the protocol to accept a login, then never answers a query."""
    conn, _ = server.accept()
    with conn:
        while True:
            (length,) = struct.unpack("!I", conn.recv(4, socket.MSG_WAITALL))
            (code,) = struct.unpack("!I", conn.recv(length - 4, socket.MSG_WAITALL)[:4])
            if code == 196608:  # protocol 3.0 start-up; anything else asks for SSL or GSS
                break
            conn.sendall(b"N")
        authentication_ok = b"R" + struct.pack("!II", 8, 0)
        ready_for_query = b"Z" + struct.pack("!I", 5) + b"I"
        conn.sendall(authentication_ok + ready_for_query)
        release.wait(20)


def test_the_postgres_probe_ends_when_the_server_stalls_after_login() -> None:
    release = threading.Event()
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        fake = threading.Thread(
            target=_postgres_that_stalls_after_login, args=(server, release), daemon=True
        )
        fake.start()
        settings = Settings(
            database_url=f"postgresql://u:p@127.0.0.1:{port}/d",
            readiness_timeout_seconds=1,
        )
        started = time.monotonic()
        try:
            # Awaited without the readiness timeout: the probe must end by itself.
            with pytest.raises(psycopg.OperationalError):
                asyncio.run(asyncio.wait_for(build_checks(settings)["postgres"](), 10))
        finally:
            release.set()
            fake.join(5)

    assert time.monotonic() - started < 5
