"""What was found out about a cell by reading the code of the library, in `clients/*/notes.toml`."""

from __future__ import annotations

import tomllib
from collections.abc import Iterable
from dataclasses import dataclass

from crashtest.clients import HERE


@dataclass(frozen=True)
class Note:
    rows: tuple[str, ...]
    outcomes: tuple[str, ...]  # what the note explains; a newer version may do something else
    why: str
    fix: str = ""
    code: str = ""  # a link to the line that decides
    docs: str = ""
    issue: str = ""  # where it was reported upstream


def notes_of(client: str) -> list[Note]:
    file = HERE / "clients" / client / "notes.toml"
    entries = tomllib.loads(file.read_text("utf-8"))["note"] if file.exists() else []
    return [
        Note(tuple(entry.pop("rows")), tuple(entry.pop("outcomes")), **entry) for entry in entries
    ]


def note_on(notes: Iterable[Note], row: str, outcome: str | None) -> Note | None:
    return next((note for note in notes if row in note.rows and outcome in note.outcomes), None)
