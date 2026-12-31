"""Run the API, the Temporal worker and the web dev server together.

Output from each process is prefixed with its name. Ctrl-C, or any one process
exiting, stops all of them (including grandchildren such as the Python process
under `uv run` or Node under `pnpm`). Stdlib only, so it runs with
`uv run --no-project python scripts/dev.py` from the repo root; `just dev`
starts the backing services and applies migrations first.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import IO

ROOT = Path(__file__).resolve().parent.parent

# name, working directory, command, ANSI colour
PROCESSES = [
    ("api", ROOT / "backend", ["uv", "run", "python", "-m", "osint_poi"], "36"),
    ("worker", ROOT / "backend", ["uv", "run", "python", "-m", "osint_poi.orchestration"], "35"),
    (
        "web",
        ROOT / "web",
        ["pnpm", "dev", "--host", "127.0.0.1", "--port", "5173", "--strictPort"],
        "33",
    ),
]


def resolve(command: list[str]) -> list[str]:
    exe = shutil.which(command[0])
    if exe is None:
        sys.exit(f"dev: '{command[0]}' is not on PATH (see CLAUDE.md prerequisites)")
    return [exe, *command[1:]]


def pump(name: str, colour: str, stream: IO[bytes], width: int) -> None:
    label = f"\x1b[{colour}m{name:<{width}}\x1b[0m |"
    for raw in iter(stream.readline, b""):
        line = raw.decode(errors="replace").rstrip()
        print(f"{label} {line}", flush=True)


def stop(proc: subprocess.Popen[bytes]) -> None:
    if sys.platform == "win32":
        if proc.poll() is not None:
            return
        # terminate() would only end uv/pnpm and orphan the server under it.
        taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "taskkill.exe")
        subprocess.run(  # noqa: S603 - fixed command, our own child's pid
            [str(taskkill), "/T", "/F", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        # Even if uv/pnpm has exited, the server under it may live on in the group.
        # PermissionError: how macOS reports a group with only zombies left.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGTERM)


def main() -> int:
    width = max(len(name) for name, *_ in PROCESSES)
    procs: list[tuple[str, subprocess.Popen[bytes]]] = []
    exited = threading.Event()
    env = {**os.environ, "FORCE_COLOR": "1", "PYTHONUNBUFFERED": "1"}

    status = 0
    # Start-up is inside the try: if a later process cannot start, or Ctrl-C comes
    # early, the ones already running are still stopped.
    try:
        for name, cwd, command, colour in PROCESSES:
            proc = subprocess.Popen(  # noqa: S603 - commands are the constants above
                resolve(command),
                cwd=cwd,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=sys.platform != "win32",
            )
            procs.append((name, proc))
            assert proc.stdout is not None  # noqa: S101 - stdout=PIPE above
            reader = threading.Thread(
                target=pump, args=(name, colour, proc.stdout, width), daemon=True
            )
            reader.start()

            def watch(p: subprocess.Popen[bytes] = proc) -> None:
                p.wait()
                exited.set()

            threading.Thread(target=watch, daemon=True).start()

        print(
            "dev: api http://127.0.0.1:8000, web http://127.0.0.1:5173. Ctrl-C stops all.",
            flush=True,
        )
        while not exited.wait(0.5):
            pass
        failed = [(n, p.returncode) for n, p in procs if p.poll() is not None]
        for name, code in failed:
            print(f"dev: {name} exited with code {code}; stopping the rest", flush=True)
        status = 1
    except KeyboardInterrupt:
        print("\ndev: stopping", flush=True)
    finally:
        for _, proc in procs:
            stop(proc)
        for _, proc in procs:
            proc.wait()
    return status


if __name__ == "__main__":
    sys.exit(main())
