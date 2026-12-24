from __future__ import annotations

import hashlib
import json
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any, ClassVar

from badweather.wire import Reply, Request

# A fixed date, so that the same request always gets the same bytes: 24 December 2026.
CREATED = 1798070400


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: str  # as the model wrote it, which means that it need not be valid JSON


@dataclass(frozen=True)
class Answer:
    text: str | None = None
    calls: tuple[ToolCall, ...] = ()
    # "end", "tools", "length" and "filter" have a name in every API. Others are sent as they are.
    stop: str = "end"


class Dialect(ABC):
    name: ClassVar[str]
    path: ClassVar[str]  # what the path of a request ends with
    stops: ClassVar[Mapping[str, str]]  # what this API calls the reasons to stop
    overloaded: ClassVar[int]  # the HTTP status for "try again later"
    heartbeat: ClassVar[bytes] = b": keep-alive\n\n"  # what keeps a silent stream open
    extra_event: ClassVar[bytes]  # an event that clients have to skip
    extra_event_at: ClassVar[int] = 1  # and its place in the stream
    has_finish_reason: ClassVar[bool] = True
    has_optional_usage: ClassVar[bool] = True

    def reply(self, answer: Answer, request: Request) -> Reply:
        """The answer in the form that the request asks for."""
        if self.wants_stream(request):
            events = tuple(self.events(answer, request))
            return Reply(
                headers={"content-type": "text/event-stream; charset=utf-8"}, events=events
            )
        return document(self.document(answer, request))

    def wants_stream(self, request: Request) -> bool:
        return bool(field_of(request, "stream"))

    def passes_broken_arguments(self, request: Request) -> bool:
        """Can the arguments of a tool call reach the program without having been checked?"""
        return True

    @abstractmethod
    def document(self, answer: Answer, request: Request) -> dict[str, Any]: ...

    @abstractmethod
    def events(self, answer: Answer, request: Request) -> Iterable[bytes]: ...

    @abstractmethod
    def read(self, reply: Reply) -> Answer:
        """The answer in a recorded reply."""

    @abstractmethod
    def error(self, status: int, headers: Mapping[str, str] | None = None) -> Reply:
        """An error response, worded the way this API words it."""

    @abstractmethod
    def error_event(self) -> bytes:
        """The event that reports an error after the stream has begun."""

    @abstractmethod
    def is_delta(self, event: Mapping[str, Any]) -> bool:
        """Does this event carry a piece of the answer?"""

    @abstractmethod
    def tools(self, request: Request) -> frozenset[str]:
        """The names of the tools that the model may call."""

    @abstractmethod
    def tool_results(self, request: Request) -> list[str]:
        """What the program says its tools returned."""


def field_of(request: Request, name: str, default: Any = None) -> Any:
    return request.json.get(name, default) if isinstance(request.json, dict) else default


def key_of(request: Request) -> str:
    """What the ids in the reply end with: the same for the same request, new for the next one.

    Programs put messages together by their ids. If a model that calls a tool a second time used the
    id of the first call, they would take one for the other.
    """
    return hashlib.sha256(request.body).hexdigest()[:12]


def document(payload: Any, status: int = 200, headers: Mapping[str, str] | None = None) -> Reply:
    return Reply(status, {"content-type": "application/json", **(headers or {})}, dump(payload))


def dump(payload: Any) -> bytes:
    """JSON the way the providers send it: compact, with characters outside ASCII as they are."""
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()


def sse(payload: Any, event: str | None = None) -> bytes:
    name = f"event: {event}\n".encode() if event else b""
    return name + b"data: " + dump(payload) + b"\n\n"


def edited(reply: Reply, change: Callable[[dict[str, Any]], dict[str, Any]]) -> Reply:
    """The same reply, with a change to its JSON body or to the JSON of each of its events."""
    if reply.events is None:
        return replace(reply, body=dump(change(json.loads(reply.body))))
    events = []
    for event in reply.events:
        payload = payload_of(event)
        name = re.match(rb"event: ?(\S+)", event)
        events.append(sse(change(payload), name and name[1].decode()) if payload else event)
    return replace(reply, events=tuple(events))


def payload_of(event: bytes) -> dict[str, Any]:
    """The JSON object in a server-sent event, or {} if there is none, as in `data: [DONE]`."""
    lines = (line[5:].strip() for line in event.splitlines() if line.startswith(b"data:"))
    try:
        payload = json.loads(b"\n".join(lines))
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def pieces(text: str) -> list[str]:
    """Cut a text into pieces of about the size of a token."""
    if text.startswith("{"):
        return re.findall(r"\w+|\W+", text)
    return re.findall(r"\S+\s*|\s+", text)


def text_of(content: Any) -> str:
    """The text of a message, whose content is a string in some requests and a list in others."""
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        content = [content]
    parts = content if isinstance(content, list) else []
    return "".join(
        text_of(p.get("text") or p.get("content") or "") for p in parts if isinstance(p, dict)
    )
