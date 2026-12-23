"""An event stream reader, written from the standard and not from the code under test.

https://html.spec.whatwg.org/multipage/server-sent-events.html#event-stream-interpretation
"""

from __future__ import annotations

import re


def read(body: bytes) -> list[tuple[str, str]]:
    """The events in a body, as pairs of type and data."""
    events: list[tuple[str, str]] = []
    kind, data = "", []
    lines = re.split(r"\r\n|\n|\r", body.decode("utf-8"))
    for line in lines:
        if not line:
            if data:
                events.append((kind or "message", "\n".join(data)))
            kind, data = "", []
            continue
        if line.startswith(":"):
            continue
        name, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if name == "event":
            kind = value
        elif name == "data":
            data.append(value)
    return events
