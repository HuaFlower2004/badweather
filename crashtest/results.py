"""The file with the measured cells. The picture, the page and the tables are made from it."""

from __future__ import annotations

import datetime
import json
import platform
import threading
from pathlib import Path
from typing import Any

from badweather.server import Visit
from badweather.wire import HangUp, Send, Wait
from crashtest.cells import Cell
from crashtest.clients import HERE, Client

FILE = HERE / "results.json"
MOST_STEPS = 40  # a stream of pings has no end


class Results:
    """Keeps the newest measurement of every cell, on disk after each one."""

    def __init__(self, file: Path = FILE) -> None:
        self.file = file
        self._lock = threading.Lock()
        self.data: dict[str, Any] = {"clients": {}, "good_weather": {}, "cells": {}, "bytes": {}}
        if file.exists():
            self.data = json.loads(file.read_text("utf-8"))

    def add(self, client: Client, cell: Cell, expected: str, fixed: bool = False) -> None:
        with self._lock:
            today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
            self.data["platform"] = f"{platform.system()} {platform.release()}"
            self.data["clients"][client.id] = {
                "title": client.title,
                "note": client.note,
                "language": client.language,
                "package": client.package,
                "version": client.version,
                "docs": client.docs,
            }
            self.data["good_weather"].setdefault(client.id, {})[cell.row] = expected
            entry = self.data["cells"].setdefault(client.id, {})
            if fixed:
                entry[cell.row]["fixed"] = {**_record(cell), "date": today}
            else:
                old = entry.get(cell.row, {})
                entry[cell.row] = {**_record(cell), "date": today}
                if "fixed" in old:
                    entry[cell.row]["fixed"] = old["fixed"]
            for visit in cell.run.visits:
                if visit.spoiled:
                    api = visit.request.path.rpartition("/v1/")[2]
                    self.data["bytes"].setdefault(cell.row, {})[api] = _transcript(visit)
                    break
            self._save()

    def _save(self) -> None:
        for key in ("clients", "good_weather", "cells", "bytes"):
            self.data[key] = dict(sorted(self.data[key].items()))
        text = json.dumps(self.data, ensure_ascii=False, indent=1) + "\n"
        draft = self.file.with_suffix(".tmp")
        draft.write_text(text, "utf-8", newline="\n")
        draft.replace(self.file)


def _record(cell: Cell) -> dict[str, Any]:
    run, verdict = cell.run, cell.verdict
    return {
        "outcome": verdict.outcome.value if verdict else None,
        "level": verdict.level.value if verdict else None,
        "evidence": verdict.evidence[:600] if verdict else "",
        "remark": verdict.remark if verdict else "",
        "exit_code": run.exit_code,
        "seconds": round(run.seconds, 1),
        "stdout": run.stdout[:3000],
        "stderr": shortened(run.stderr, 2500),
        "requests": len(run.visits),
        "visits": [_visit(visit, run.visits[0].at) for visit in run.visits[:12]],
    }


def _visit(visit: Visit, start: float) -> dict[str, Any]:
    head = next((step.data for _, step in visit.sent if isinstance(step, Send)), b"")
    return {
        "at": round(visit.at - start, 1),
        "path": visit.request.path,
        "answer": visit.turn,
        "spoiled": visit.spoiled,
        "status": int(head[9:12]) if head else None,
        "end": visit.end,
    }


def shortened(text: str, size: int) -> str:
    """Both ends of a long text: Python prints an error last, Node prints it first."""
    return text if len(text) <= size else f"{text[: size // 2]}\n[…]\n{text[-size // 2 :]}"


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
