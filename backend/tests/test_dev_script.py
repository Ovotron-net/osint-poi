"""scripts/dev.py stops everything it started, however start-up or shutdown goes."""

import importlib.util
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")

ROOT = Path(__file__).resolve().parents[2]

# Stands in for uv/pnpm: starts a server in its own process group, then waits.
WRAPPER = """
import subprocess, sys
server = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
open(sys.argv[1], "w").write(str(server.pid) + "\\n")
server.wait()
"""


@pytest.fixture
def dev() -> ModuleType:
    spec = importlib.util.spec_from_file_location("dev_script", ROOT / "scripts" / "dev.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _server_pid(pid_file: Path) -> int:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if pid_file.exists() and pid_file.read_text().endswith("\n"):
            return int(pid_file.read_text())
        time.sleep(0.02)
    raise AssertionError("the wrapper did not start its server")


def _is_running(pid: int) -> bool:
    """False once the process is gone, or a zombie nobody has reaped yet."""
    state = subprocess.run(  # noqa: S603 - fixed command
        ["/bin/ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False
    ).stdout.strip()
    return state != "" and not state.startswith("Z")


def _wait_until_stopped(pid: int) -> bool:
    deadline = time.monotonic() + 5
    while _is_running(pid) and time.monotonic() < deadline:
        time.sleep(0.02)
    return not _is_running(pid)


def test_stop_reaches_the_server_after_its_wrapper_was_killed(
    dev: ModuleType, tmp_path: Path
) -> None:
    wrapper = subprocess.Popen(  # noqa: S603 - fixed command
        [sys.executable, "-c", WRAPPER, str(tmp_path / "pid")], start_new_session=True
    )
    server = _server_pid(tmp_path / "pid")
    wrapper.kill()
    wrapper.wait()
    assert _is_running(server)

    try:
        dev.stop(wrapper)

        assert _wait_until_stopped(server)
        dev.stop(wrapper)  # and an empty group is fine
    finally:
        if _is_running(server):
            os.kill(server, signal.SIGKILL)


def test_a_process_that_cannot_start_stops_the_ones_already_running(
    dev: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_resolve = dev.resolve

    def resolve(command: list[str]) -> list[str]:
        if command[0] == "missing-tool":
            _server_pid(tmp_path / "pid")  # the first process is fully up by now
        resolved: list[str] = real_resolve(command)
        return resolved

    monkeypatch.setattr(dev, "resolve", resolve)
    monkeypatch.setattr(
        dev,
        "PROCESSES",
        [
            ("first", tmp_path, [sys.executable, "-c", WRAPPER, str(tmp_path / "pid")], "36"),
            ("second", tmp_path, ["missing-tool"], "35"),
        ],
    )

    with pytest.raises(SystemExit, match="missing-tool"):
        dev.main()

    server = _server_pid(tmp_path / "pid")
    try:
        assert _wait_until_stopped(server)
    finally:
        if _is_running(server):
            os.kill(server, signal.SIGKILL)
