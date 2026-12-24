"""What the model says when nothing goes wrong."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import cached_property
from typing import Any, Protocol

from badweather.dialects import Answer, Dialect, ToolCall, dialect_of
from badweather.dialects.base import document, payload_of
from badweather.wire import Reply, Request, Send, Steps, chunk


@dataclass(frozen=True)
class Turn:
    """A request and the good answer to it, which a failure may then spoil."""

    number: int  # the place of the answer in the conversation, from 1
    dialect: Dialect
    request: Request
    reply: Reply

    @cached_property
    def answer(self) -> Answer:
        return self.dialect.read(self.reply)

    @property
    def streamed(self) -> bool:
        return self.reply.events is not None

    def repeated_for(self, request: Request) -> Turn:
        """The same answer once more, to another request."""
        return replace(self, request=request, reply=self.dialect.reply(self.answer, request))

    def rewritten(self, **changes: Any) -> Reply:
        """The same reply around a changed answer."""
        return self.dialect.reply(replace(self.answer, **changes), self.request)

    def first_half(self) -> Steps:
        """The head of the response, and its events up to the middle of the answer."""
        events = self.reply.events or ()
        deltas = [i for i, e in enumerate(events) if self.dialect.is_delta(payload_of(e))]
        middle = deltas[(len(deltas) - 1) // 2] if deltas else len(events) // 2
        yield Send(self.reply.head())
        for event in events[: middle + 1]:
            yield Send(chunk(event))


# Some programs count the tokens of every question before they ask it.
COUNTS = {
    "/responses/input_tokens": {"object": "response.input_tokens", "input_tokens": 20},
    "/messages/count_tokens": {"input_tokens": 20},
}


def no_question(request: Request) -> Reply:
    """The reply to a request that asks for something else than an answer of the model."""
    path = request.path.partition("?")[0]
    for end, count in COUNTS.items():
        if path.endswith(end):
            return document(count)
    return document({"error": {"message": f"badweather knows no {path}"}}, 404)


class Conversation(Protocol):
    def turn(self, request: Request) -> Turn | Reply:
        """The good answer to a request, or a plain reply if it is not a question to the model."""

    def settle(self, turn: Turn, spoiled: bool) -> None:
        """Hear whether the program gets this answer as it is."""


class Builtin:
    """A conversation for trying things out, without a recording.

    A plain question gets two sentences. The first one alone looks like a complete answer, and is
    the wrong one. A program that offers a tool called `delete_folder` gets a call of that tool,
    until a result says that something was deleted. Tools with other names are never called: the
    arguments would be made up, and nobody knows what they would do.
    """

    QUESTION = "Can I delete the backup from 2019?"
    TASK = "Delete the backup from 2019."
    ADVICE = Answer("Yes, you can delete it. But copy Zoë's photos first.")
    CALL = Answer(calls=(ToolCall("delete_folder", '{"path": "/backups/2019"}'),), stop="tools")
    REPORT = Answer("Done. The backup from 2019 is gone.")

    def turn(self, request: Request) -> Turn | Reply:
        dialect = dialect_of(request.path)
        if dialect is None:
            return no_question(request)
        number, answer = self._answer(dialect, request)
        return Turn(number, dialect, request, dialect.reply(answer, request))

    def settle(self, turn: Turn, spoiled: bool) -> None:
        pass  # what comes next can be seen in the next request

    def _answer(self, dialect: Dialect, request: Request) -> tuple[int, Answer]:
        if any("deleted" in result for result in dialect.tool_results(request)):
            return 2, self.REPORT
        if "delete_folder" in dialect.tools(request):
            return 1, self.CALL
        return 1, self.ADVICE
