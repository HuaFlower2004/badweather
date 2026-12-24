"""What a program and the real API said to each other, in a file.

The file holds the paths, the requests and the answers, so prompts are in it. Headers are not, apart
from the content type of the answers. The keys that came with the requests are removed wherever else
they turn up.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from badweather.dialects import Dialect, dialect_of
from badweather.wire import Reply

FILE = Path(".badweather") / "recording.json"
FORMAT = 1

# The headers in which clients send something secret.
CREDENTIALS = re.compile(r"authorization|cookie|.*(key|token|secret).*", re.IGNORECASE)


class BadRecording(ValueError):
    """The file cannot be used. The message says why, for the person who gave it."""


@dataclass(frozen=True)
class Exchange:
    path: str  # without the query, which is another place for a key
    request: Any  # the JSON, or the text if it is something else
    reply: Reply

    @property
    def dialect(self) -> Dialect | None:
        return dialect_of(self.path)


def secrets_in(headers: Iterable[tuple[str, str]]) -> set[str]:
    """The values that must not be written to disk."""
    values = [value for name, value in headers if CREDENTIALS.fullmatch(name)]
    # "Bearer sk-…" is secret as a whole, and so is its last word alone.
    return {part for value in values for part in (value, value.split(" ")[-1]) if len(part) >= 6}


def save(file: Path, exchanges: Iterable[Exchange], secrets: Iterable[str] = ()) -> None:
    entries = [
        {
            "path": exchange.path,
            "request": exchange.request,
            "status": exchange.reply.status,
            "content_type": exchange.reply.headers.get("content-type", ""),
            **_body(exchange.reply),
        }
        for exchange in exchanges
    ]
    text = json.dumps({"badweather": FORMAT, "exchanges": entries}, ensure_ascii=False, indent=1)
    for secret in sorted(secrets, key=len, reverse=True):
        text = text.replace(json.dumps(secret, ensure_ascii=False)[1:-1], "(removed)")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text + "\n", "utf-8", newline="\n")


def load(file: Path) -> list[Exchange]:
    try:
        data = json.loads(file.read_text("utf-8"))
        if data["badweather"] != FORMAT:
            raise BadRecording(f"{file} was written by another version of badweather.")
        return [_exchange(entry) for entry in data["exchanges"]]
    except FileNotFoundError:
        raise BadRecording(f"There is no recording at {file}.") from None
    except (OSError, UnicodeDecodeError) as problem:
        raise BadRecording(f"{file} cannot be read: {problem}") from None
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError):
        raise BadRecording(f"{file} is not a recording of badweather.") from None


def split_events(body: bytes) -> tuple[bytes, ...]:
    """Cut a stream after each blank line."""
    return tuple(re.findall(rb".+?(?:\r\n\r\n|\n\n|\r\r)|.+\Z", body, re.DOTALL))


def _body(reply: Reply) -> dict[str, Any]:
    if reply.events is None:
        return {"body": reply.body.decode("utf-8", "replace")}
    return {"events": [event.decode("utf-8", "replace") for event in reply.events]}


def _exchange(entry: dict[str, Any]) -> Exchange:
    events = entry.get("events")
    reply = Reply(
        int(entry["status"]),
        {"content-type": entry["content_type"]},
        body=b"" if events is not None else entry["body"].encode(),
        events=None if events is None else tuple(event.encode() for event in events),
    )
    return Exchange(entry["path"], entry["request"], reply)
