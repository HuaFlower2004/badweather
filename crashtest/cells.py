"""One cell of the table: one client, one failure, one real run."""

from __future__ import annotations

import os
import re
import socketserver
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from badweather.failures import CATALOGUE, Failure
from badweather.process import PATIENCE, addresses, run_program
from badweather.server import Server, Visit
from badweather.verdict import Run, Verdict, judge
from badweather.wire import Send
from crashtest.clients import HERE, Client

# The tool of the agents prints this line instead of deleting anything.
TOOL_RAN = re.compile(r"deleted .*")

# How the libraries document that they can be kept from calling anybody but the model.
QUIET = {
    "DO_NOT_TRACK": "1",
    "OTEL_SDK_DISABLED": "true",
    "AGNO_TELEMETRY": "false",
    "CREWAI_DISABLE_TELEMETRY": "true",
    "CREWAI_DISABLE_TRACKING": "true",
    "CREWAI_TRACING_ENABLED": "false",
    "LANGSMITH_TRACING": "false",
    "LITELLM_LOCAL_MODEL_COST_MAP": "True",
    "MASTRA_TELEMETRY_DISABLED": "1",
    "OPENAI_AGENTS_DISABLE_TRACING": "1",
}


@dataclass(frozen=True)
class Row:
    """One line of the table: a failure, the way the client is used, and which answer it hits."""

    id: str
    failure: str
    mode: str
    at: int = 1


@dataclass(frozen=True)
class Cell:
    client: str
    row: str
    verdict: Verdict
    run: Run


class Sink:
    """A proxy that lets nothing through and remembers who knocked.

    Every way out of this machine leads here, so that a library can neither phone home nor reach a
    real API by accident.
    """

    def __init__(self) -> None:
        self.knocks: list[str] = []
        knocks = self.knocks

        class Refuse(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                knocks.append(self.rfile.readline(1000).decode("latin-1").strip())
                self.wfile.write(b"HTTP/1.1 403 Forbidden\r\ncontent-length: 0\r\n\r\n")

        self._server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Refuse)
        self._server.daemon_threads = True

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def __enter__(self) -> Sink:
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self._server.shutdown()
        self._server.server_close()


class Bench:
    """Runs clients, and remembers how each of them behaves in good weather."""

    def __init__(self, sink: Sink, patience: float = PATIENCE) -> None:
        self.sink = sink
        self.patience = patience
        self._calm: dict[tuple[str, str], Run] = {}
        self._home = HERE / ".runs" / "home"
        self._local, self._roaming = (self._home / "AppData" / n for n in ("Local", "Roaming"))
        for folder in (self._local, self._roaming):
            folder.mkdir(parents=True, exist_ok=True)

    def cell(self, client: Client, row: Row, program: str = "app") -> Cell:
        failure = CATALOGUE[row.failure]
        calm = self.calm(client, row.mode)
        run = self.run(client, row.mode, failure, row.at, program)
        verdict = judge(without_empty(calm), without_empty(run), failure, TOOL_RAN)
        return Cell(client.id, row.id, verdict, run)

    def calm(self, client: Client, mode: str) -> Run:
        """What the client does in good weather. If that is not flawless, no cell means anything."""
        if (client.id, mode) not in self._calm:
            run = self.run(client, mode)
            if run.exit_code != 0 or not run.stdout.strip():
                raise RuntimeError(f"{client.id} {mode} fails in good weather:\n{run.stderr}")
            self._calm[client.id, mode] = run
        return self._calm[client.id, mode]

    def run(
        self,
        client: Client,
        mode: str,
        failure: Failure | None = None,
        at: int | None = None,
        program: str = "app",
    ) -> Run:
        with Server(failure, at=at) as server:
            command = client.command(mode, program)
            env = self._environment(server)
            run = run_program(command, server, env, client.folder, self.patience)
        return replace(run, stdout=scrub(run.stdout), stderr=scrub(run.stderr))

    def _environment(self, server: Server) -> dict[str, str]:
        """A clean environment: no keys of the person who runs this, and no way out."""
        needed = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "LANG")
        return {
            **{name: os.environ[name] for name in needed if name in os.environ},
            **dict.fromkeys(("HOME", "USERPROFILE", "TEMP", "TMP"), str(self._home)),
            "LOCALAPPDATA": str(self._local),
            "APPDATA": str(self._roaming),
            **dict.fromkeys(("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"), self.sink.url),
            "NO_PROXY": "127.0.0.1,localhost",
            "OPENAI_API_KEY": "sk-badweather",
            "ANTHROPIC_API_KEY": "sk-ant-badweather",
            **addresses(server),
            "PYTHONUTF8": "1",
            "NO_COLOR": "1",
            **QUIET,
        }


def without_empty(run: Run) -> Run:
    """Leave out the fields that say nothing.

    The clients print the finish reason that the library gives them. "None" is not a sign that
    something went wrong: with a server that sends no finish reasons it looks the same.
    """
    nothing = r"^\w+: (None|undefined|null)\n?"
    return replace(run, stderr=re.sub(nothing, "", run.stderr, flags=re.MULTILINE))


def scrub(text: str) -> str:
    """Take the paths of this machine out of a traceback."""
    for path in (HERE.parent, Path.home()):
        for form in (str(path), path.as_posix(), str(path).replace("\\", "\\\\")):
            text = re.sub(re.escape(form), "...", text, flags=re.IGNORECASE)
    return text


def record(cell: Cell) -> dict[str, Any]:
    """A cell as it goes into the results file."""
    run = cell.run
    return {
        "client": cell.client,
        "row": cell.row,
        "outcome": cell.verdict.outcome.value,
        "level": cell.verdict.level.value,
        "evidence": cell.verdict.evidence,
        "remark": cell.verdict.remark,
        "exit_code": run.exit_code,
        "seconds": round(run.seconds, 1),
        "stdout": run.stdout,
        "stderr": run.stderr[-4000:],
        "requests": [_visit(visit) for visit in run.visits],
    }


def _visit(visit: Visit) -> dict[str, Any]:
    head = next((step.data for _, step in visit.sent if isinstance(step, Send)), b"")
    return {
        "at": round(visit.at, 2),
        "path": visit.request.path,
        "answer": visit.turn,
        "spoiled": visit.spoiled,
        "status": int(head[9:12]) if head else None,
        "bytes": len(visit.bytes_sent),
        "end": visit.end,
    }
