"""python -m crashtest.page [folder]    build the page with the table, in one file"""

from __future__ import annotations

import difflib
import html
import json
import sys
from itertools import groupby
from pathlib import Path
from string import Template
from typing import Any

from badweather.failures import Group
from badweather.report import shortened
from badweather.verdict import Level, level_of
from crashtest.clients import HERE, Client
from crashtest.notes import note_on, notes_of
from crashtest.results import Results
from crashtest.table import SYMBOLS, Table, meanings, symbol, table, word

PARTS = HERE / "page"
REPOSITORY = "https://github.com/HuaFlower2004/badweather"
LANGUAGES = {"Python": "py", "TypeScript": "ts"}


def build(folder: Path) -> Path:
    results = Results()
    the_table = table()
    parts = {name: (PARTS / name).read_text("utf-8") for name in ("style.css", "script.js")}
    intro = (
        f"{the_table.libraries} libraries, {len(the_table.rows)} ways to fail, "
        f"{len(the_table.measured)} real runs with default settings. Each cell is one run of a "
        "small program, written the way the library's own quick start does it, against a local API "
        f'that fails on purpose. The server and all of this is <a href="{REPOSITORY}">'
        "badweather</a>. Click a cell to see what was sent, what came out, and what helps. "
        f"Measured on {_dates(the_table)} with the versions that stand under the names."
    )
    page = Template((PARTS / "index.html").read_text("utf-8")).substitute(
        description=f"{the_table.libraries} LLM SDKs and agent frameworks, "
        f"{len(the_table.rows)} API failures, measured.",
        intro=intro,
        style=parts["style.css"],
        script=parts["script.js"],
        legend=_legend(),
        groups="\n".join(
            f'          <option value="{group.name}">{group.value}</option>' for group in Group
        ),
        table=_table(the_table),
        rules=_rules(),
        footer=_footer(results.data["platform"]),
        # A closing tag inside the data would end the script.
        data=json.dumps(_data(the_table, results), ensure_ascii=False).replace("</", "<\\/"),
    )
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / "index.html"
    file.write_text(page, "utf-8", newline="\n")
    return file


def _legend() -> str:
    texts = {
        Level.FINE: "right, or a clear error",
        Level.POOR: "you see that something is wrong, but not what",
        Level.BAD: "nobody notices: a wrong result, or an endless loop",
    }
    words = {Level.FINE: "right", Level.POOR: "flagged", Level.BAD: "silent"}
    return "\n".join(
        f'    <li><span class="cell {level.value}"><b>{SYMBOLS[level]}</b> {words[level]}</span>'
        f"{text}</li>"
        for level, text in texts.items()
    )


def _table(the_table: Table) -> str:
    lines = ['      <thead>\n        <tr><th rowspan="2">Failure</th>']
    for language, clients in groupby(the_table.clients, lambda client: client.language):
        lines.append(
            f'        <th colspan="{len(list(clients))}" data-language="{language}">{language}</th>'
        )
    lines.append("        </tr><tr>")
    for client in the_table.clients:
        note = f"<small>{html.escape(client.note)}</small>" if client.note else ""
        lines.append(
            f'        <th scope="col" data-client="{client.id}"><span>'
            f'<a href="{client.docs}">{html.escape(client.title)}</a></span>{note}'
            f"<small>{_version(the_table, client)}</small></th>"
        )
    lines.append("        </tr>\n      </thead>\n      <tbody>")
    for group, rows in groupby(the_table.rows, lambda row: row.group):
        lines.append(
            f'      <tr class="group" data-group="{group.name}"><th scope="colgroup">'
            f"{group.value}</th></tr>"
        )
        for row in rows:
            title = html.escape(row.name)
            cells = "".join(_cell(the_table, client, row) for client in the_table.clients)
            lines.append(
                f'      <tr data-group="{group.name}"><th scope="row">{title}</th>{cells}</tr>'
            )
    return "\n".join([*lines, "      </tbody>"])


def _cell(the_table: Table, client: Client, row: Any) -> str:
    cell = the_table.cell(client, row)
    if cell is None:
        return '<td class="none" title="This cannot happen with the API that it uses">·</td>'
    label = html.escape(f"{client.title}: {row.name}: {cell['outcome']}")
    return (
        f'<td><a class="cell {cell["level"]}" href="#{client.id}/{row.id}" aria-label="{label}">'
        f"<b>{symbol(cell)}</b> {word(cell)}</a></td>"
    )


def _rules() -> str:
    lines = [
        "    <p>The rules look only at what anybody can see from outside: the exit code, the "
        "output, and whether the program still runs. They are applied from top to bottom, and the "
        "first one that fits counts.</p>",
        "    <dl>",
    ]
    for outcome, meaning in meanings().items():
        level = level_of(outcome)
        cell = {"level": level.value, "outcome": outcome.value}
        lines.append(
            f'      <dt><span class="cell {level.value}"><b>{symbol(cell)}</b> {word(cell)}'
            f"</span></dt><dd>{html.escape(meaning)}</dd>"
        )
    lines.append("    </dl>")
    lines.append(
        "    <p>What counts as good depends on the failure. After ten minutes of "
        "<code>Retry-After</code>, for example, waiting is fine. A cell also turns yellow when the "
        "library asked more often than makes sense.</p>"
    )
    return "\n".join(lines)


def _dates(the_table: Table) -> str:
    dates = sorted({cell["date"] for cell in the_table.measured})
    return dates[0] if len(dates) == 1 else f"{dates[0]} to {dates[-1]}"


def _footer(platform: str) -> str:
    return (
        f"Measured on {platform}. The program of each cell, the rules and the server are "
        f'in <a href="{REPOSITORY}/tree/main/crashtest">the repository</a>, and one command '
        "repeats a cell. If a cell is unfair to a library, please open an issue."
    )


def _version(the_table: Table, client: Client) -> str:
    """The version of the cells, which need not be the one that is installed."""
    versions = {cell["version"] for cell in the_table.cells[client.id].values()}
    return max(versions, key=lambda version: [int(n) for n in version.split(".") if n.isdigit()])


def _data(the_table: Table, results: Results) -> dict[str, Any]:
    clients = [_client(client) for client in the_table.clients]
    cells = {}
    for client in the_table.clients:
        notes = notes_of(client.id)
        cells[client.id] = {
            row.id: _shown(cell, note_on(notes, row.id, cell["outcome"]))
            for row in the_table.rows
            if (cell := the_table.cell(client, row))
        }
    return {
        "symbols": {level.value: SYMBOLS[level] for level in Level},
        "clients": clients,
        "rows": [_row(row) for row in the_table.rows],
        "cells": cells,
        "good": {
            client: {mode: calm["stdout"] for mode, calm in modes.items()}
            for client, modes in results.data["good_weather"].items()
        },
        "bytes": results.data["bytes"],
    }


def _client(client: Client) -> dict[str, Any]:
    suffix = LANGUAGES[client.language]
    app, fixed = (client.folder / f"{name}.{suffix}" for name in ("app", "fixed"))
    before = app.read_text("utf-8")
    after = fixed.read_text("utf-8") if fixed.exists() else before
    diff = difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=2)
    return {
        "id": client.id,
        "title": client.title + (f" ({client.note})" if client.note else ""),
        "language": client.language,
        "app": before,
        "diff": ["⋯" if line.startswith("@@") else line for line in list(diff)[2:]],
    }


def _row(row: Any) -> dict[str, Any]:
    failure = row.failure
    return {
        "id": row.id,
        "title": row.name,
        "mode": row.mode,
        "sends": failure.sends,
        "good": failure.good,
        "sources": [{"says": source.says, "url": source.url} for source in failure.sources],
    }


def _shown(cell: dict[str, Any], note: Any) -> dict[str, Any]:
    """The parts of a cell that the page shows."""
    names = ("outcome", "level", "remark", "exit_code", "seconds", "requests", "visits")
    shown = {name: cell[name] for name in (*names, "date", "version")}
    shown["stdout"] = shortened(cell["stdout"], 1200)
    shown["stderr"] = shortened(cell["stderr"], 3000)
    if note:
        shown["note"] = {
            name: value
            for name in ("why", "fix", "code", "docs", "issue")
            if (value := getattr(note, name))
        }
    if fixed := cell.get("fixed"):
        shown["fixed"] = {name: fixed[name] for name in ("outcome", "level")}
    return shown


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / "site"
    file = build(target)
    print(f"{file}, {file.stat().st_size / 1024:.0f} KB")
