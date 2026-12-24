"""The file with the measured cells. The picture, the page and the tables are made from it."""

from __future__ import annotations

import datetime
import json
import platform
import threading
from pathlib import Path
from typing import Any

from badweather.server import Visit
from badweather.verdict import Run
from badweather.wire import HangUp, Request, Send, Wait
from crashtest.cells import Cell, verdict_on
from crashtest.clients import HERE, Client
from crashtest.rows import ROWS, Row

FILE = HERE / "results.json"
MOST_STEPS = 40  # a stream of pings has no end
MOST_VISITS = 12  # and some agents ask thousands of times


class Results:
    """Keeps the newest measurement of every cell, on disk after each one."""

    def __init__(self, file: Path = FILE) -> None:
        self.file = file
        self._lock = threading.Lock()
        self.data: dict[str, Any] = {"clients": {}, "good_weather": {}, "cells": {}, "bytes": {}}
        if file.exists():
            self.data = json.loads(file.read_text("utf-8"))

    def add(self, client: Client, row: Row, cell: Cell, calm: Run, fixed: bool = False) -> None:
        with self._lock:
            self.data["platform"] = f"{platform.system()} {platform.release()}"
            self.data["clients"][client.id] = {
                "title": client.title,
                "note": client.note,
                "language": client.language,
                "package": client.package,
                "version": client.version,
                "docs": client.docs,
            }
            self.data["good_weather"].setdefault(client.id, {})[row.mode] = {
                "stdout": calm.stdout,
                "stderr": calm.stderr,
            }
            record = {**_record(cell), "version": client.version, "date": _today()}
            row_of_cells = self.data["cells"].setdefault(client.id, {})
            if fixed:
                row_of_cells[row.id]["fixed"] = record
            else:
                old = row_of_cells.get(row.id, {})
                row_of_cells[row.id] = {**record, **{k: old[k] for k in old if k == "fixed"}}
                self._keep_bytes(row, cell.run)
            self.save()

    def cell(self, client: str, row: Row, fixed: bool = False) -> dict[str, Any] | None:
        cell = self.data["cells"].get(client, {}).get(row.id)
        return cell.get("fixed") if cell and fixed else cell

    def judge_again(self) -> list[str]:
        """Apply the rules to the saved outputs, and say what changes."""
        changes = []
        for client, cells in self.data["cells"].items():
            for row in ROWS:
                saved = cells.get(row.id, {})
                for name, record in ((row.id, saved), (f"{row.id} fixed", saved.get("fixed"))):
                    if not record or not record["outcome"]:
                        continue
                    before = record["outcome"], record["level"]
                    record.update(self._judged(client, row, record))
                    if before != (record["outcome"], record["level"]):
                        after = f"{record['outcome']} ({record['level']})"
                        changes.append(f"{client} {name}: {' ('.join(before)}) -> {after}")
        return changes

    def _judged(self, client: str, row: Row, record: dict[str, Any]) -> dict[str, str]:
        good = self.data["good_weather"][client][row.mode]
        calm = Run(0, good["stdout"], good["stderr"], 0)
        return _verdict_fields(verdict_on(calm, _run_of(record), row))

    def _keep_bytes(self, row: Row, run: Run) -> None:
        for visit in run.visits:
            if visit.spoiled:
                api = visit.request.path.rpartition("/v1/")[2]
                self.data["bytes"].setdefault(row.id, {})[api] = _transcript(visit)
                return

    def save(self) -> None:
        for key in ("clients", "good_weather", "cells", "bytes"):
            self.data[key] = dict(sorted(self.data[key].items()))
        text = json.dumps(self.data, ensure_ascii=False, indent=1) + "\n"
        draft = self.file.with_suffix(".tmp")
        draft.write_text(text, "utf-8", newline="\n")
        draft.replace(self.file)


def _today() -> str:
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def _record(cell: Cell) -> dict[str, Any]:
    run = cell.run
    return {
        **_verdict_fields(cell.verdict),
        "exit_code": run.exit_code,
        "seconds": round(run.seconds, 1),
        "stdout": run.stdout,
        "stderr": run.stderr,
        "requests": len(run.visits),
        "visits": [_visit(visit, run.visits[0].at) for visit in run.visits[:MOST_VISITS]],
    }


def _verdict_fields(verdict: Any) -> dict[str, str | None]:
    if verdict is None:
        return {"outcome": None, "level": None, "evidence": "", "expected": "", "remark": ""}
    return {
        "outcome": verdict.outcome.value,
        "level": verdict.level.value,
        "evidence": verdict.evidence[:600],
        "expected": verdict.expected[:600],
        "remark": verdict.remark,
    }


def _run_of(record: dict[str, Any]) -> Run:
    """The run that a record is about, with everything that the rules look at."""
    visits = [
        Visit(Request("POST", visit["path"], {}), visit["at"], spoiled=visit["spoiled"])
        for visit in record["visits"]
    ]
    visits += visits[-1:] * (record["requests"] - len(visits))
    output = record["stdout"], record["stderr"]
    return Run(record["exit_code"], *output, record["seconds"], visits)


def _visit(visit: Visit, start: float) -> dict[str, Any]:
    head = next((step.data for _, step in visit.sent if isinstance(step, Send)), b"")
    return {
        "at": round(visit.at - start, 1),
        "path": visit.request.path,
        "answer": visit.turn and visit.turn.number,
        "spoiled": visit.spoiled,
        "status": int(head[9:12]) if head else None,
        "end": visit.end,
    }


def _transcript(visit: Visit) -> list[str]:
    """What was sent, one packet per line, long ones shortened."""
    lines = []
    for _, step in visit.sent[:MOST_STEPS]:
        if isinstance(step, Send):
            text = step.data.decode("utf-8", "backslashreplace").replace("\u2028", "\\u2028")
            lines.append(text if len(text) <= 420 else f"{text[:280]} […] {text[-120:]}")
        elif isinstance(step, Wait):
            lines.append(f"({'nothing, forever' if step.seconds > 1e5 else 'one second'})")
        elif isinstance(step, HangUp):
            lines.append(f"({'RST' if step.reset else 'FIN'})")
    if len(visit.sent) > MOST_STEPS:
        lines.append("(and so on)")
    return lines
