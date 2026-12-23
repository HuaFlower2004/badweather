"""The three APIs that badweather speaks.

An `Answer` is what a model says in one turn, in the words of no particular API. A `Dialect` turns
it into the bytes of one API, as a document or as a stream, and reads it back from a recording.
"""

from __future__ import annotations

from badweather.dialects.base import Answer, Dialect, ToolCall, pieces
from badweather.dialects.chat import Chat
from badweather.dialects.messages import Messages
from badweather.dialects.responses import Responses

DIALECTS: tuple[Dialect, ...] = (Chat(), Responses(), Messages())

__all__ = ["DIALECTS", "Answer", "Dialect", "ToolCall", "dialect_of", "pieces"]


def dialect_of(path: str) -> Dialect | None:
    """The API of a request path. Clients disagree about the `/v1`, so only the end counts."""
    path = path.partition("?")[0].rstrip("/")
    return next((dialect for dialect in DIALECTS if path.endswith(dialect.path)), None)
