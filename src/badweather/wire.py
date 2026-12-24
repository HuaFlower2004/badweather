"""HTTP/1.1 on raw asyncio streams.

A web framework decides on its own how bytes become packets and how a connection ends. Here these
two are the point: a stream has to break at one exact place, with a FIN or with a RST.
"""

from __future__ import annotations

import asyncio
import json
import socket
import struct
import sys
from collections.abc import AsyncIterator, Iterator, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from http import HTTPStatus
from typing import Any

# The pause after each packet. Without it a client that has something to do between two reads finds
# several packets in one, and if it mishandles a character cut in two, it never gets to see one.
GAP = 0.01

FOREVER = 1e6
LAST_CHUNK = b"0\r\n\r\n"


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    headers: Mapping[str, str]  # names in lower case
    body: bytes = b""

    @cached_property
    def json(self) -> Any:
        try:
            return json.loads(self.body)
        except ValueError:
            return None


@dataclass(frozen=True)
class Send:
    """One packet."""

    data: bytes


@dataclass(frozen=True)
class Wait:
    """Say nothing, and keep the connection open."""

    seconds: float


@dataclass(frozen=True)
class HangUp:
    """End the connection: a FIN reads as the end of the file, a RST as an error."""

    reset: bool = False


Step = Send | Wait | HangUp
Steps = Iterator[Step]


@dataclass(frozen=True)
class Reply:
    """A whole HTTP response: a document, or a stream of server-sent events."""

    status: int = 200
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes = b""
    events: tuple[bytes, ...] | None = None

    def head(self) -> bytes:
        headers = dict(self.headers)
        if self.events is None:
            headers["content-length"] = str(len(self.body))
        else:
            headers["transfer-encoding"] = "chunked"
        lines = [f"HTTP/1.1 {self.status} {reason(self.status)}"]
        lines += [f"{name}: {value}" for name, value in headers.items()]
        return "\r\n".join([*lines, "", ""]).encode("latin-1")

    def steps(self) -> Steps:
        if self.events is None:
            yield Send(self.head() + self.body)
            return
        yield Send(self.head())
        for event in self.events:
            yield Send(chunk(event))
        yield Send(LAST_CHUNK)


def reason(status: int) -> str:
    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return "Overloaded" if status == 529 else "Unknown"


def chunk(data: bytes) -> bytes:
    return b"%x\r\n%s\r\n" % (len(data), data)


async def read_request(reader: asyncio.StreamReader) -> Request | None:
    """The next request on this connection, or None when the client has no more."""
    try:
        head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1")
        first, *lines = head.rstrip("\r\n").split("\r\n")
        method, path, _ = first.split(" ", 2)
        pairs = (line.partition(":") for line in lines)
        headers = {name.strip().lower(): value.strip() for name, _, value in pairs}
        if headers.get("transfer-encoding", "").lower() == "chunked":
            body = b"".join([part async for part in _chunks(reader)])
        else:
            body = await reader.readexactly(int(headers.get("content-length", 0)))
    except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError, ValueError):
        return None
    return Request(method, path, headers, body)


async def _chunks(reader: asyncio.StreamReader) -> AsyncIterator[bytes]:
    while size := int((await reader.readline()).split(b";")[0], 16):
        yield await reader.readexactly(size)
        await reader.readline()
    while (await reader.readline()).strip():
        pass  # trailers


async def play(step: Step, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> bool:
    """Do one step. False means that the connection is over, whoever ended it."""
    if isinstance(step, Send):
        writer.write(step.data)
        await writer.drain()
        await asyncio.sleep(GAP)
        return True
    if isinstance(step, Wait):
        # Nobody pipelines requests here, so a read returns only when the client goes away.
        try:
            await asyncio.wait_for(reader.read(1), step.seconds)
        except asyncio.TimeoutError:
            return True
        return False
    if step.reset:
        # What was sent before a RST and not yet read by the client is lost. Give it time to read.
        await asyncio.sleep(20 * GAP)
        _linger_zero(writer)
        writer.transport.abort()
    else:
        writer.close()
    return False


def _linger_zero(writer: asyncio.StreamWriter) -> None:
    """Make close() send a RST: a socket that lingers for 0 seconds drops its connection."""
    linger = struct.pack("hh" if sys.platform == "win32" else "ii", 1, 0)
    writer.get_extra_info("socket").setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
