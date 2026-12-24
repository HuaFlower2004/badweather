"""One cell of the table: one client, one failure, one real run."""

from __future__ import annotations

import ctypes
import os
import re
import sys
import threading
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path

from badweather.failures import Failure
from badweather.process import PATIENCE, run_program
from badweather.report import shortened
from badweather.verdict import Run, Verdict, judge
from crashtest.clients import HERE, Client
from crashtest.rows import Row
from crashtest.stage import Certificate, Stage

# The tool of the agents prints this line instead of deleting anything.
TOOL_RAN = re.compile(r"deleted .*")

LONGEST = 6000  # characters of stdout and of stderr

# Windows words these in the language of its user. This is how it words them in English.
SOCKET_ERRORS = {
    10053: "An established connection was aborted by the software in your host machine",
    10054: "An existing connection was forcibly closed by the remote host",
}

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
class Cell:
    client: str
    row: str
    run: Run
    verdict: Verdict | None  # None: this cannot happen with the API that the client uses


class FailsInGoodWeather(Exception):
    """The program does not work with this version of the library, so its cells mean nothing."""


class Bench:
    """Runs clients, and remembers how each of them behaves in good weather."""

    def __init__(self, patience: float = PATIENCE) -> None:
        self.patience = patience
        self.refused: set[str] = set()  # whom the clients tried to reach apart from the APIs
        self._calm: dict[tuple[str, str], Run] = {}
        self._calming: defaultdict[tuple[str, str], threading.Lock] = defaultdict(threading.Lock)
        self._certificate = Certificate(HERE / ".runs" / "certificate")
        self._home = HERE / ".runs" / "home"
        self._local, self._roaming = (self._home / "AppData" / n for n in ("Local", "Roaming"))
        for folder in (self._local, self._roaming):
            folder.mkdir(parents=True, exist_ok=True)

    def cell(self, client: Client, row: Row, program: str = "app") -> Cell:
        calm = self.calm(client, row.mode)
        run = self.run(client, row.mode, row.failure, row.at, program)
        happened = any(visit.spoiled for visit in run.visits)
        return Cell(client.id, row.id, run, verdict_on(calm, run, row) if happened else None)

    def calm(self, client: Client, mode: str) -> Run:
        """What the client does in good weather."""
        key = (client.id, mode)
        with self._calming[key]:
            if key not in self._calm:
                self._calm[key] = self.run(client, mode)
            run = self._calm[key]
        if run.exit_code != 0 or not run.stdout.strip():
            raise FailsInGoodWeather(f"{client.id} {mode} fails in good weather:\n{run.stderr}")
        return run

    def run(
        self,
        client: Client,
        mode: str,
        failure: Failure | None = None,
        at: int | None = None,
        program: str = "app",
    ) -> Run:
        with Stage(self._certificate, failure, at) as stage:
            command = client.command(mode, program)
            env = self._environment(stage)
            run = run_program(command, stage, env, client.folder, self.patience)
        self.refused.update(stage.refused)
        # What is saved is what is judged, so that anybody can apply the rules to the saved output.
        private = [path for path in (HERE.parent, client.interpreter, Path.home()) if path]
        stdout, stderr = (
            shortened(scrub(text, private), LONGEST) for text in (run.stdout, run.stderr)
        )
        return replace(run, stdout=stdout, stderr=stderr)

    def _environment(self, stage: Stage) -> dict[str, str]:
        """A clean environment: no keys of the person who runs this, and no way out."""
        needed = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "LANG")
        return {
            **{name: os.environ[name] for name in needed if name in os.environ},
            **dict.fromkeys(("HOME", "USERPROFILE", "TEMP", "TMP"), str(self._home)),
            "LOCALAPPDATA": str(self._local),
            "APPDATA": str(self._roaming),
            **stage.way,
            "OPENAI_API_KEY": "sk-badweather",
            "ANTHROPIC_API_KEY": "sk-ant-badweather",
            "PYTHONUTF8": "1",
            "NODE_NO_WARNINGS": "1",
            "NO_COLOR": "1",
            **QUIET,
        }


def verdict_on(calm: Run, run: Run, row: Row) -> Verdict:
    return judge(without_empty(calm), without_empty(run), row.failure, TOOL_RAN)


def without_empty(run: Run) -> Run:
    """Leave out the fields that say nothing.

    The clients print the finish reason that the library gives them. "None" is not a sign that
    something went wrong: with a server that sends no finish reasons it looks the same.
    """
    nothing = r"^\w+: (None|undefined|null)\n?"
    return replace(run, stderr=re.sub(nothing, "", run.stderr, flags=re.MULTILINE))


def scrub(text: str, paths: Iterable[Path]) -> str:
    """Take out of a traceback what comes from this machine: its paths, and its language."""
    if sys.platform == "win32":
        for code, english in SOCKET_ERRORS.items():
            text = text.replace(ctypes.FormatError(code).strip(), english)
    for path in paths:
        for form in (str(path), path.as_posix(), str(path).replace("\\", "\\\\")):
            text = re.sub(re.escape(form), "...", text, flags=re.IGNORECASE)
    return text
