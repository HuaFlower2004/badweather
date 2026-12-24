"""A proxy that passes everything on to the real API and keeps a copy without the keys."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from collections.abc import Mapping
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.response import addinfourl

from badweather.recording import Exchange, secrets_in, split_events
from badweather.wire import LAST_CHUNK, Reply, chunk

OPENAI, ANTHROPIC = "https://api.openai.com/v1", "https://api.anthropic.com"

# Headers that belong to one connection and not to the message. The encoding is among them because
# a compressed answer would be of no use in a recording.
HOP = {"host", "connection", "content-length", "transfer-encoding", "accept-encoding", "expect"}

LAST_ANSWER = 10.0  # seconds to wait for the end of an answer when the program is gone


class Recorder:
    """Listens on this machine, and forwards to the addresses that the program would have used.

    It has one address for each API, `/openai/v1` and `/anthropic`, because some paths, like
    `/v1/models`, exist in both.
    """

    def __init__(self, openai: str = OPENAI, anthropic: str = ANTHROPIC) -> None:
        self.secrets: set[str] = set()
        self._exchanges: list[Exchange] = []
        self._open = 0  # requests with an answer that is still on its way
        self._change = threading.Condition()
        self._upstream = {"/openai/v1": openai.rstrip("/"), "/anthropic": anthropic.rstrip("/")}
        recorder = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self) -> None:
                recorder._pass_on(self)

            do_GET = do_DELETE = do_PUT = do_PATCH = do_POST

            def log_message(self, *_: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True

    @property
    def openai_url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}/openai/v1"

    @property
    def anthropic_url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}/anthropic"

    def __enter__(self) -> Recorder:
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    @property
    def exchanges(self) -> list[Exchange]:
        """What was said, in the order of the requests.

        Many programs are gone as soon as they have seen the last event. That can be before the
        answer is in the list, so this waits for it.
        """
        with self._change:
            self._change.wait_for(lambda: not self._open, LAST_ANSWER)
            return list(self._exchanges)

    def _pass_on(self, client: BaseHTTPRequestHandler) -> None:
        prefix = next((p for p in self._upstream if client.path.startswith(p + "/")), None)
        if prefix is None or client.headers.get("transfer-encoding"):
            client.send_error(404 if prefix is None else 411)
            return
        body = client.rfile.read(int(client.headers.get("content-length") or 0))
        rest = client.path.removeprefix(prefix)
        self.secrets |= secrets_in(client.headers.items())
        headers = {n: v for n, v in client.headers.items() if n.lower() not in HOP}
        request = urllib.request.Request(
            self._upstream[prefix] + rest,
            data=body or None,
            headers={**headers, "accept-encoding": "identity"},
            method=client.command,
        )
        path = ("/v1" if prefix.endswith("/v1") else "") + rest.partition("?")[0]
        with self._change:
            place = len(self._exchanges)
            self._exchanges.append(Exchange(path, _parsed(body), Reply(502)))
            self._open += 1
        try:
            self._exchanges[place] = Exchange(path, _parsed(body), _forward(client, request))
        finally:
            with self._change:
                self._open -= 1
                self._change.notify_all()


def _forward(client: BaseHTTPRequestHandler, request: urllib.request.Request) -> Reply:
    """Ask the real API, pass its answer on, and return what it was."""
    answer: addinfourl
    try:
        answer = urllib.request.build_opener(_NoRedirect).open(request)
    except urllib.error.HTTPError as error:
        answer = error  # an answer like any other, only not a 200
    except OSError as problem:
        message = f"badweather could not reach {request.type}://{request.host}: {problem}"
        _send(client, 502, {"content-type": "text/plain"}, message.encode())
        return Reply(502)
    with answer:
        status = answer.status or 200
        kind = answer.headers.get("content-type", "")
        kept = {n: v for n, v in answer.headers.items() if n.lower() not in HOP}
        if kind.startswith("text/event-stream"):
            events = split_events(_relay(client, answer, kept))
            return Reply(status, {"content-type": kind}, events=events)
        document = answer.read()
        _send(client, status, kept, document)
        return Reply(status, {"content-type": kind}, document)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Hands a redirect to the program, as if the proxy were not there."""

    def redirect_request(self, *_: Any) -> None:
        return None


def _parsed(body: bytes) -> Any:
    try:
        return json.loads(body)
    except ValueError:
        return body.decode("utf-8", "replace")


def _send(
    client: BaseHTTPRequestHandler, status: int, headers: Mapping[str, str], body: bytes
) -> None:
    client.send_response_only(status)
    for name, value in {**headers, "content-length": str(len(body))}.items():
        client.send_header(name, value)
    client.end_headers()
    client.wfile.write(body)


def _relay(client: BaseHTTPRequestHandler, answer: Any, headers: Mapping[str, str]) -> bytes:
    """Pass a stream on as it comes, and return the whole of it.

    Many programs hang up when they have seen the last event. The rest is read all the same, so
    that the recording is complete.
    """
    client.send_response_only(answer.status)
    for name, value in {**headers, "transfer-encoding": "chunked"}.items():
        client.send_header(name, value)
    client.end_headers()
    whole = b""
    client_listens = True

    def pass_on(data: bytes) -> None:
        nonlocal client_listens
        try:
            if client_listens:
                client.wfile.write(data)
        except ConnectionError:
            client_listens = False

    try:
        while data := answer.read1(1 << 16):
            whole += data
            pass_on(chunk(data))
        pass_on(LAST_CHUNK)
    except (OSError, HTTPException):
        client.close_connection = True  # the API broke off, and so does the proxy
    return whole
