"""python -m crashtest.picture [folder]    draw the table of the README, for light and for dark"""

from __future__ import annotations

import html
import sys
from collections.abc import Iterator
from itertools import groupby
from pathlib import Path

from badweather.verdict import Level
from crashtest.clients import HERE
from crashtest.rows import ROWS
from crashtest.table import Table, table, word

# The rows in which the libraries differ most, in few words. The page has all of them.
COLUMNS = {
    "rate-limit-long": ("429, wait", "10 minutes"),
    "html-page-stream": ("web page", "instead of", "a stream"),
    "error-in-stream": ("error event", "in a stream"),
    "cut-stream": ("stream", "just ends"),
    "stall": ("stream", "goes silent"),
    "empty": ("nothing in", "the answer"),
    "cut-tool-call": ("stream ends", "inside a", "tool call"),
    "length-tool-stream": ("token limit", "inside a", "tool call"),
    "outage-after-tool": ("three 500s", "after the", "tool ran"),
    "tool-loop": ("the same", "tool call", "forever"),
}
LEFT, COLUMN, ROW, HEAD, EDGE = 160, 70, 25, 112, 12
WIDTH = LEFT + COLUMN * len(COLUMNS) + EDGE
FONT = "system-ui,-apple-system,'Segoe UI',Helvetica,Arial,sans-serif"

THEMES = {
    "light": {
        "surface": "#ffffff",
        "ink": "#191919",
        "quiet": "#666666",
        "line": "#e7e7e7",
        "good": "#087f1a",
        "poor": "#fdf0cf",
        "poor-ink": "#5c4000",
        "bad": "#cf2f30",
        "bad-ink": "#ffffff",
    },
    "dark": {
        "surface": "#0d1117",
        "ink": "#efefef",
        "quiet": "#a3a3a3",
        "line": "#303030",
        "good": "#53c556",
        "poor": "#3d3010",
        "poor-ink": "#fbd27a",
        "bad": "#cf3a3b",
        "bad-ink": "#ffffff",
    },
}

# The box, the text and the mark of a cell. The marks are drawn, because not every font has them.
LOOKS = {
    Level.FINE: ("none", "ink", "good", "M-3.5.3-1 3 3.700-3"),
    Level.POOR: ("poor", "poor-ink", "poor-ink", "M0-3.500V.7M0 3.200v.1"),
    Level.BAD: ("bad", "bad-ink", "bad-ink", "M-2.700-2.700 2.700 2.700M2.700-2.700-2.700 2.700"),
}


def draw(the_table: Table, colours: dict[str, str]) -> str:
    groups = [
        (language, list(clients))
        for language, clients in groupby(the_table.clients, lambda client: client.language)
    ]
    height = HEAD + ROW * (len(the_table.clients) + len(groups)) + 44
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" '
        f'height="{height}" font-family="{FONT}" font-size="12">',
        f"<title>What {the_table.libraries} LLM libraries do when the API fails</title>",
        f'<rect width="{WIDTH}" height="{height}" rx="8" fill="{colours["surface"]}"/>',
        *_heading(the_table, colours),
    ]
    y = HEAD
    for language, clients in groups:
        parts.append(_text(EDGE, y + 17, language, colours["quiet"], size=11, weight=600))
        y += ROW
        for client in clients:
            name = f"{client.title} ({client.note.split()[0]})" if client.note else client.title
            parts.append(_text(EDGE, y + 17, name, colours["ink"], size=12.5))
            for position, id in enumerate(COLUMNS):
                row = next(row for row in ROWS if row.id == id)
                cell = the_table.cell(client, row)
                parts.append(_cell(LEFT + position * COLUMN, y, cell, colours))
            y += ROW
    parts += _legend(y + 26, colours)
    return "\n".join([*parts, "</svg>"]) + "\n"


def _heading(the_table: Table, colours: dict[str, str]) -> Iterator[str]:
    title = f"What {the_table.libraries} LLM libraries do when the API fails"
    yield _text(EDGE, 28, title, colours["ink"], size=17, weight=650)
    dates = sorted(cell["date"] for cell in the_table.measured)
    subtitle = f"default settings, one real run per cell, {dates[-1]}"
    yield _text(WIDTH - EDGE, 28, subtitle, colours["quiet"], anchor="end")
    for position, lines in enumerate(COLUMNS.values()):
        for number, line in enumerate(reversed(lines)):
            x, y = LEFT + (position + 0.5) * COLUMN - 1, HEAD - 12 - 13.5 * number
            yield _text(x, y, line, colours["ink"], size=11.5, anchor="middle")
    yield (
        f'<path d="M{EDGE} {HEAD - 2}H{WIDTH - EDGE}" stroke="{colours["line"]}" stroke-width="1"/>'
    )


def _cell(x: float, y: float, cell: dict | None, colours: dict[str, str]) -> str:
    middle = x + COLUMN / 2 - 1
    if cell is None:
        return _text(middle, y + 17, "·", colours["quiet"], anchor="middle")
    return _box(x + 1, y + 1, COLUMN - 4, Level(cell["level"]), word(cell), colours)


def _box(x: float, y: float, width: float, level: Level, text: str, colours: dict[str, str]) -> str:
    fill, ink, mark, path = LOOKS[level]
    lines = text.split()
    size = 12 if len(lines) == 1 else 10
    # The width of the text is a guess. Only the distance of the mark from it depends on that.
    half = max(len(line) for line in lines) * size * 0.26
    middle = x + width / 2
    parts = []
    if fill != "none":
        box = f'width="{width}" height="{ROW - 3}" rx="4" fill="{colours[fill]}"'
        parts.append(f'<rect x="{x:g}" y="{y:g}" {box}/>')
    parts.append(
        f'<path transform="translate({middle - half - 3:.1f} {y + 11:g})" d="{path}" fill="none" '
        f'stroke="{colours[mark]}" stroke-width="1.900" stroke-linecap="round" '
        'stroke-linejoin="round"/>'
    )
    weight = 600 if level is Level.BAD else 400
    baselines = [15.5] if len(lines) == 1 else [9.8, 18.8]
    for line, baseline in zip(lines, baselines, strict=True):
        parts.append(
            _text(middle + 5, y + baseline, line, colours[ink], size, weight, anchor="middle")
        )
    return "".join(parts)


def _legend(y: float, colours: dict[str, str]) -> Iterator[str]:
    x = EDGE
    for level, example, text, width in (
        (Level.FINE, "right", "the right result, or a clear error", 280),
        (Level.POOR, "flagged", "something is wrong, but not clear", 280),
        (Level.BAD, "silent", "wrong, and nobody notices", 0),
    ):
        yield _box(x, y - 15, 62, level, example, colours)
        yield _text(x + 70, y, text, colours["quiet"])
        x += width


def _text(
    x: float,
    y: float,
    text: str,
    colour: str,
    size: float = 12,
    weight: int = 400,
    anchor: str = "start",
) -> str:
    more = f' font-weight="{weight}"' if weight != 400 else ""
    more += f' text-anchor="{anchor}"' if anchor != "start" else ""
    return (
        f'<text x="{x:g}" y="{y:g}" font-size="{size:g}" fill="{colour}"{more}>'
        f"{html.escape(text)}</text>"
    )


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / "docs" / "assets"
    folder.mkdir(parents=True, exist_ok=True)
    the_table = table()
    for name, colours in THEMES.items():
        file = folder / f"table-{name}.svg"
        file.write_text(draw(the_table, colours), "utf-8", newline="\n")
        print(file)
