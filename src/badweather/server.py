"""The local LLM API that fails on purpose."""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from collections import Counter
from dataclasses import dataclass, field

from badweather.conversation import Builtin, Conversation, Turn
from badweather.failures import Failure
from badweather.wire import HangUp, Reply, Request, Send, Step, play, read_request

# Clients count the seconds of a Retry-After from a slightly later moment than the server does.
TOLERANCE = 0.1


@dataclass
class Visit:
    """One request, and everything that was sent back."""

    request: Request
    at: float  # seconds since the server started
    turn: Turn | None = None  # the answer that it asked for; None if it was no question
    spoiled: bool = False
    sent: list[tuple[float, Step]] = field(default_factory=list)
    end: str = "still open"

    @property
    def bytes_sent(self) -> bytes:
        return b"".join(step.data for _, step in self.sent if isinstance(step, Send))


class Server:
    """Answers from a conversation, and lets one failure loose on it.

        with Server(CATALOGUE["cut-stream"]) as server:
            client = OpenAI(base_url=server.openai_url, api_key="none")

    The failure strikes answer number `at` of the conversation, or every answer if `at` is None. One
    that passes hits the first attempts, and the next one gets the good answer. After that it starts
    over, so that a second run of a program sees the same as the first. One that stays hits every
    later request too.
    """

    def __init__(
        self,
        failure: Failure | None = None,
        conversation: Conversation | None = None,
        at: int | None = None,
        port: int = 0,
    ) -> None:
        self.failure = failure
        self.conversation = conversation or Builtin()
        self.at = at
        self.port = port
        self.visits: list[Visit] = []
        self._attempts: Counter[int] = Counter()  # that a passing failure hit, for each answer
        self._onset: tuple[float, Turn] | None = None  # when a lasting failure began, and where
        self._connections: set[asyncio.Task[None]] = set()
        self._ready: threading.Event = threading.Event()
        self._problem: Exception | None = None
        self.first_request: float | None = None  # on the clock of time.perf_counter

    @property
    def anthropic_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def openai_url(self) -> str:
        return f"{self.anthropic_url}/v1"

    def __enter__(self) -> Server:
        self._thread = threading.Thread(target=self._run, name="badweather", daemon=True)
        self._thread.start()
        self._ready.wait()
        if self._problem:
            raise self._problem
        return self

    def __exit__(self, *_: object) -> None:
        self._loop.call_soon_threadsafe(self._stop.set)
        self._thread.join()

    def _run(self) -> None:
        # Not the default loop of Windows: that one shuts a socket down before it closes it, which
        # turns every RST into a FIN.
        self._loop = asyncio.SelectorEventLoop()
        try:
            self._loop.run_until_complete(self._serve())
        except (OSError, OverflowError) as problem:  # the port is taken, or is no port at all
            self._problem = problem
            self._ready.set()
        finally:
            self._loop.close()

    async def _serve(self) -> None:
        self._stop = asyncio.Event()
        self._start = time.perf_counter()
        server = await asyncio.start_server(self._connect, "127.0.0.1", self.port, limit=2**20)
        self.port = server.sockets[0].getsockname()[1]
        self._ready.set()
        await self._stop.wait()
        server.close()
        for connection in self._connections:
            connection.cancel()
        await asyncio.gather(*self._connections, return_exceptions=True)

    async def _connect(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._connections.add(task)
        try:
            if await self.welcome(reader, writer):
                while request := await read_request(reader):
                    if not await self._answer(request, reader, writer):
                        break
        except asyncio.CancelledError:
            pass  # the server stops
        finally:
            self._connections.discard(task)
            with contextlib.suppress(ConnectionError):
                writer.close()

    async def welcome(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> bool:
        """What comes before the first request of a connection. False turns the client away."""
        return True

    async def _answer(
        self, request: Request, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> bool:
        """Answer one request. False means that the connection is over."""
        self.first_request = self.first_request or time.perf_counter()
        visit = Visit(request, self._now())
        self.visits.append(visit)
        turn = self.conversation.turn(request)
        if isinstance(turn, Reply):
            steps = turn.steps()
        else:
            visit.turn = turn
            victim = self._victim(turn)
            visit.spoiled = victim is not None
            self.conversation.settle(turn, visit.spoiled)
            steps = self.failure.spoil(victim) if self.failure and victim else turn.reply.steps()
        for step in steps:
            visit.sent.append((self._now(), step))
            try:
                alive = await play(step, reader, writer)
            except ConnectionError:
                alive = False
            if not alive:
                visit.end = "the client left"
                if isinstance(step, HangUp):
                    visit.end = "reset" if step.reset else "closed"
                return False
        visit.end = "complete"
        return True

    def _victim(self, turn: Turn) -> Turn | None:
        """The answer that the failure spoils now, or None if this request has good weather."""
        failure = self.failure
        if failure is None:
            return None
        if self._onset:
            began, first = self._onset
            if failure.seconds is None or self._now() - began < failure.seconds - TOLERANCE:
                return first.repeated_for(turn.request)
            self._onset = None
            return None
        if self.at not in (None, turn.number) or not failure.needs(turn):
            return None
        if failure.times is None or failure.seconds is not None:
            self._onset = (self._now(), turn)
            return turn
        if self._attempts[turn.number] >= failure.times:
            self._attempts[turn.number] = 0
            return None
        self._attempts[turn.number] += 1
        return turn

    def _now(self) -> float:
        return time.perf_counter() - self._start
