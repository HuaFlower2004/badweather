"""What the page and the picture have in common: the words, the numbers, the cells in order."""

from __future__ import annotations

import inspect
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from badweather.report import SYMBOLS
from badweather.verdict import Level, Outcome
from crashtest.clients import Client, load
from crashtest.results import Results
from crashtest.rows import ROWS, Row

# One word for each outcome, to stand in a small cell next to the symbol of its level.
WORDS = {
    Outcome.RIGHT: "right",
    Outcome.CLEAR: "error",
    Outcome.CONFUSING: "unclear",
    Outcome.FLAGGED: "flagged",
    Outcome.NOTHING: "empty",
    Outcome.WAITING: "waiting",
    Outcome.SILENT: "silent",
    Outcome.WRONG_ACTION: "wrong action",
}


@dataclass(frozen=True)
class Table:
    clients: tuple[Client, ...]
    rows: tuple[Row, ...]
    cells: dict[str, dict[str, Any]]  # client, then row

    def cell(self, client: Client, row: Row) -> dict[str, Any] | None:
        """The measured cell, or None if this cannot happen with the API that the client uses."""
        cell = self.cells[client.id].get(row.id)
        return cell if cell and cell["outcome"] else None

    @property
    def libraries(self) -> int:
        """Without counting a library twice that is tested with two APIs."""
        return len({(client.language, client.package) for client in self.clients})

    @property
    def measured(self) -> list[dict[str, Any]]:
        cells = (self.cell(client, row) for client in self.clients for row in self.rows)
        return [cell for cell in cells if cell]

    def count(self, level: Level) -> int:
        return Counter(cell["level"] for cell in self.measured)[level.value]


def table() -> Table:
    """The results as they are in the file. A library without results does not appear."""
    cells = Results().data["cells"]
    clients = [client for client in load().values() if client.id in cells]
    clients.sort(key=lambda client: (client.language, client.title.lower(), client.note))
    return Table(tuple(clients), ROWS, cells)


def symbol(cell: dict[str, Any]) -> str:
    return SYMBOLS[Level(cell["level"])]


def word(cell: dict[str, Any]) -> str:
    return WORDS[Outcome(cell["outcome"])]


def meanings() -> dict[Outcome, str]:
    """The sentences under the members of `Outcome`, which are the rules."""
    source = inspect.getsource(Outcome)
    found = re.findall(r'(\w+) = "[^"]+"\n\s+"""(.*?)"""', source, re.DOTALL)
    return {Outcome[name]: " ".join(text.split()) for name, text in found}
