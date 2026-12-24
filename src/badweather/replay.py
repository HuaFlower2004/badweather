"""The model of a recording: it says again what the real one said."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import Any

from badweather.conversation import Turn
from badweather.dialects import Answer
from badweather.dialects.base import document
from badweather.recording import BadRecording, Exchange
from badweather.wire import Reply, Request


class Replay:
    """Finds the recorded answer for each request.

    A request that is in the recording word for word gets the answer it got then. Others are normal:
    a program puts the time into its prompt, or reports a tool call that a failure has spoiled. They
    get the first answer that has not come through yet.
    """

    def __init__(self, exchanges: Sequence[Exchange]) -> None:
        # What went wrong while recording is not a part of the conversation: a 429, for example,
        # that the client got over by asking again.
        self.answers = [e for e in exchanges if e.dialect and e.reply.status == 200]
        self._others = [e for e in exchanges if not e.dialect]
        self._through: set[int] = set()  # the answers that the program got as they are
        self._spoiled: int | None = None
        self._lock = threading.Lock()
        if not self.answers:
            raise BadRecording("There is no answer of a model in this recording.")

    def turn(self, request: Request) -> Turn | Reply:
        path = request.path.partition("?")[0]
        body = request.json if request.json is not None else request.body.decode("utf-8", "replace")
        with self._lock:
            position = self._find(path, body)
        if position is None:
            return self._other(path, body)
        exchange = self.answers[position]
        assert exchange.dialect is not None
        return Turn(position + 1, exchange.dialect, request, exchange.reply)

    def settle(self, turn: Turn, spoiled: bool) -> None:
        with self._lock:
            if spoiled:
                self._spoiled = turn.number - 1
            else:
                self._through.add(turn.number - 1)

    def _find(self, path: str, body: Any) -> int | None:
        places = [i for i, e in enumerate(self.answers) if path.endswith(_api(e))]
        if not places:
            return None
        same = [i for i in places if self.answers[i].request == body]
        if same:
            return next((i for i in same if i not in self._through), same[-1])
        for i in places:
            if i not in self._through and not self._went_on_without(i, body):
                return i
        # The program asks more than it did in the recording. The last word of the model ends most
        # conversations.
        last_words = [i for i in places if not self._answer(i).calls]
        return (last_words or places)[-1]

    def _went_on_without(self, position: int, body: Any) -> bool:
        """Did the program take a spoiled text for the answer, and go on?

        Then the model does not say it again. It does repeat a tool call that was spoiled, because
        what it wants has not happened.
        """
        if position != self._spoiled or self._answer(position).calls:
            return False
        return _length(body) > _length(self.answers[position].request)

    def _answer(self, position: int) -> Answer:
        exchange = self.answers[position]
        assert exchange.dialect is not None
        return exchange.dialect.read(exchange.reply)

    def _other(self, path: str, body: Any) -> Reply:
        """Embeddings, lists of models and the like, which are never spoiled."""
        same_path = [e for e in self._others if e.path == path]
        found = [e for e in same_path if e.request == body] or same_path
        if found:
            return found[0].reply
        return document({"error": {"message": f"{path} is not in the recording"}}, 404)


def _api(exchange: Exchange) -> str:
    assert exchange.dialect is not None
    return exchange.dialect.path


def _length(body: Any) -> int:
    """The number of messages in a request. The ones that the API remembers count as one."""
    if not isinstance(body, dict):
        return 0
    messages = body.get("messages") or body.get("input")
    remembered = body.get("previous_response_id") or (
        (body.get("thread") or {}).get("type") == "continue"
    )
    return (len(messages) if isinstance(messages, list) else 1) + bool(remembered)
