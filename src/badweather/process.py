"""Running somebody else's program: start it, wait for it, stop it and everything it started."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from badweather.server import Server
from badweather.verdict import Run

if TYPE_CHECKING:
    from badweather.recorder import Recorder

PATIENCE = 60.0  # seconds after the first request
STARTUP = 120.0  # seconds until the first request: importing a framework can take a while


def addresses(server: Server | Recorder) -> dict[str, str]:
    """The variables from which the SDKs and frameworks take the address of the API."""
    return {
        "OPENAI_BASE_URL": server.openai_url,
        "OPENAI_API_BASE": server.openai_url,  # LlamaIndex, and others from before 2024
        "ANTHROPIC_BASE_URL": server.anthropic_url,
    }


def surroundings(server: Server | Recorder) -> dict[str, str]:
    """The environment of this process, with the API moved to this machine."""
    local = "127.0.0.1,localhost"
    env = {**os.environ, **addresses(server)}
    for name in ("NO_PROXY", "no_proxy"):
        env[name] = f"{env[name]},{local}" if env.get(name) else local
    env.setdefault("PYTHONUNBUFFERED", "1")  # or the output of a stopped program would be lost
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def run_program(
    command: Sequence[str],
    server: Server,
    env: Mapping[str, str],
    cwd: Path | None = None,
    patience: float = PATIENCE,
) -> Run:
    """Run a program against a server until it ends or the patience runs out."""
    started = time.perf_counter()
    process = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=dict(env),
        cwd=cwd,
        # A process group of its own, so that its children can be stopped together with it.
        start_new_session=sys.platform != "win32",
    )
    exit_code: int | None = None
    try:
        while True:
            try:
                stdout, stderr = process.communicate(timeout=0.1)
                exit_code = process.returncode
                break
            except subprocess.TimeoutExpired:
                first = server.first_request
                over = first + patience if first else started + STARTUP
                if time.perf_counter() > over:
                    kill_tree(process)
                    stdout, stderr = process.communicate()
                    break
    except BaseException:
        kill_tree(process)
        raise
    seconds = time.perf_counter() - (server.first_request or started)
    return Run(exit_code, _text(stdout), _text(stderr), seconds, tuple(server.visits))


def kill_tree(process: subprocess.Popen[bytes]) -> None:
    """Stop a process and all of its descendants. Only ever called for a process we started."""
    if process.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        os.killpg(process.pid, signal.SIGKILL)


def _text(output: bytes) -> str:
    return output.decode("utf-8", "replace").replace("\r\n", "\n")
