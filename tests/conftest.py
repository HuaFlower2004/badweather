from __future__ import annotations

import json
import socket
import time
from dataclasses import dataclass

import pytest

from badweather.failures import CATALOGUE
from badweather.server import Server

PATHS = {"chat": "/v1/chat/completions", "responses": "/v1/responses", "messages": "/v1/messages"}

TOOLS = {
    "chat": [{"type": "function", "function": {"name": "delete_folder", "parameters": {}}}],
    "responses": [{"type": "function", "name": "delete_folder", "parameters": {}}],
    "messages": [{"name": "delete_folder", "input_schema": {}, "eager_input_streaming": True}],
}


@dataclass(frozen=True)
class Response:
    """What a client sees when it looks at the socket itself."""

    head: str
    packets: tuple[bytes, ...]  # of the body
    end: str  # "last chunk", "length", "FIN" or "RST"

    @property
    def status(self) -> int:
        return int(self.head.split()[1])

    @property
    def body(self) -> bytes:
        data = b"".join(self.packets)
        if "transfer-encoding: chunked" not in self.head:
            return data
        body = b""
        while data and not data.startswith(b"0\r\n"):
            size, _, data = data.partition(b"\r\n")
            body += data[: int(size, 16)]
            data = data[int(size, 16) + 2 :]
        return body


def request_body(api: str, stream: bool = False, tools: bool = False, **more: object) -> dict:
    question = "input" if api == "responses" else "messages"
    body: dict = {"model": "m", question: [{"role": "user", "content": "hello"}], **more}
    if stream:
        body["stream"] = True
    if tools:
        body["tools"] = TOOLS[api]
    return body


def ask(server: Server, api: str, body: dict | None = None, timeout: float = 5) -> Response:
    """One request on a plain socket, so that no HTTP client hides anything."""
    data = json.dumps(body if body is not None else request_body(api)).encode()
    head, packets, end = b"", [], "timeout"
    deadline = time.monotonic() + timeout  # for the whole answer: a ping resets any other clock
    with socket.create_connection(("127.0.0.1", server.port), timeout) as connection:
        connection.sendall(
            f"POST {PATHS[api]} HTTP/1.1\r\ncontent-length: {len(data)}\r\n\r\n".encode() + data
        )
        try:
            while (left := deadline - time.monotonic()) > 0:
                connection.settimeout(left)
                packet = connection.recv(1 << 16)
                if not packet:
                    end = "FIN"
                    break
                if not head:
                    head, _, packet = packet.partition(b"\r\n\r\n")
                if packet:
                    packets.append(packet)
                if b"content-length" in head and packets:
                    end = "length"
                    break
                if packet.endswith(b"0\r\n\r\n"):
                    end = "last chunk"
                    break
        except ConnectionResetError:
            end = "RST"
        except TimeoutError:
            pass
    return Response(head.decode(), tuple(packets), end)


@pytest.fixture
def server():
    """Starts a server with a failure, and stops it after the test."""
    running: list[Server] = []

    def start(failure: str | None = None, **options: object) -> Server:
        new = Server(CATALOGUE[failure] if failure else None, **options)
        running.append(new.__enter__())
        return new

    yield start
    for each in running:
        each.__exit__()
