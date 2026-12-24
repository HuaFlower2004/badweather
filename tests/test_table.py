"""The published table: it follows from the saved outputs, and what is said about it is true."""

from __future__ import annotations

import json
import re
from collections import Counter

import pytest

pytest.importorskip("tomllib", reason="the crash test needs Python 3.11")

from badweather.verdict import Level
from crashtest import page, picture
from crashtest.clients import HERE, load
from crashtest.notes import note_on, notes_of
from crashtest.results import FILE, Results
from crashtest.rows import ROWS
from crashtest.table import table

CLIENTS = load()


@pytest.fixture(scope="module")
def results() -> Results:
    return Results()


def test_every_cell_was_measured(results):
    missing = [
        (client.id, row.id)
        for client in CLIENTS.values()
        for row in ROWS
        if row.mode in client.modes and not results.cell(client.id, row)
    ]
    assert missing == []


def test_the_verdicts_follow_from_the_saved_outputs(results):
    assert results.judge_again() == []


def test_a_bad_cell_comes_with_a_reason_and_with_a_fix_that_was_measured(results):
    for client in CLIENTS:
        notes = notes_of(client)
        for row in ROWS:
            cell = results.cell(client, row)
            if cell and cell["level"] == Level.BAD.value:
                note = note_on(notes, row.id, cell["outcome"])
                assert note, f"{client} {row.id} needs a note"
                assert note.code, f"{client} {row.id} needs a link to the line that decides"
                assert note.fix, f"{client} {row.id} needs a fix"
                assert cell["fixed"]["level"] != Level.BAD.value, f"{client} {row.id}"


def test_no_note_explains_what_did_not_happen(results):
    for client in CLIENTS:
        for note in notes_of(client):
            for id in note.rows:
                row = next(row for row in ROWS if row.id == id)
                outcome = results.cell(client, row)["outcome"]
                assert outcome in note.outcomes, f"{client} {id} is {outcome}"


def test_a_link_to_the_code_names_the_version_that_was_measured():
    for client in CLIENTS.values():
        for note in notes_of(client.id):
            if note.code:
                assert re.search(r"\.\w+#L\d+(-L\d+)?$", note.code), note.code
                assert "/main/" not in note.code


def test_the_readmes_say_what_is_in_the_table(results):
    the_table = table()
    bad = Counter(
        row.id
        for client in the_table.clients
        for row in the_table.rows
        if (cell := the_table.cell(client, row)) and cell["level"] == Level.BAD.value
    )
    said = {
        "README.md": [
            f"{the_table.libraries} LLM libraries",
            f"10 of the {len(ROWS)} situations",
            f"In {bad['cut-stream']} of {len(the_table.clients)} programs",
            f"All {bad.total()} red cells",
        ],
        "README.zh-CN.md": [
            f"{the_table.libraries} 个常用的大模型库",
            f"{len(ROWS)} 种情况",
            f"{len(the_table.clients)} 个程序里有 {bad['cut-stream']} 个",
            f"{bad.total()} 个红格子加上",
        ],
    }
    assert len(picture.COLUMNS) == 10
    assert bad["tool-loop"] == 5
    for name, sentences in said.items():
        text = " ".join((HERE.parent / name).read_text("utf-8").split())
        assert [each for each in sentences if each not in text] == []
        for client, row_id in re.findall(r"badweather/#([\w-]+)/([\w-]+)", text):
            row = next(row for row in ROWS if row.id == row_id)
            assert results.cell(client, row), f"{client} {row_id}"


def test_nothing_private_is_in_the_file():
    text = FILE.read_text("utf-8")
    assert not re.search(r"[A-Z]:\\\\Users|/home/|/Users/|uv-python", text)


def test_the_page_asks_for_nothing_else(tmp_path):
    text = page.build(tmp_path).read_text("utf-8")
    head = text.partition('<script type="application/json"')[0]
    assert not re.search(r"<(link|script|img|iframe)[^>]+(src|href)=.?https?:", head)
    assert "@import" not in head
    assert "url(" not in head
    data = re.search(r'id="data">(.*?)</script>', text, re.DOTALL)
    assert len(json.loads(data[1].replace("<\\/", "</"))["clients"]) == len(CLIENTS)


@pytest.mark.parametrize("theme", picture.THEMES)
def test_the_picture_shows_the_results(theme):
    drawn = (HERE.parent / "docs" / "assets" / f"table-{theme}.svg").read_text("utf-8")
    assert drawn == picture.draw(table(), picture.THEMES[theme]), "python -m crashtest.picture"
