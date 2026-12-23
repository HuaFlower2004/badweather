"""The catalogue of failures.

Each one is a function that takes the good answer and says what to send instead. Around it stands
everything there is to know about it: how often it strikes, what counts as a good reaction and why,
and where it was seen. The docstring says which bytes are sent.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum

from badweather.conversation import Turn
from badweather.dialects import ToolCall, pieces
from badweather.verdict import Outcome
from badweather.wire import LAST_CHUNK, Reply, Send, Steps, chunk

RIGHT, CLEAR, FLAGGED = Outcome.RIGHT, Outcome.CLEAR, Outcome.FLAGGED


class Group(str, Enum):
    HTTP = "Before the answer"
    STREAM = "In the middle of a stream"
    ANSWER = "In the answer"
    TOOLS = "In a tool call"


@dataclass(frozen=True)
class Failure:
    id: str
    title: str
    group: Group
    sends: str
    weather: Callable[[Turn], Reply | Steps]
    good: str  # what a good client does, and why
    seen: tuple[str, ...]  # where it happens in real life, and where the good reaction is described
    names: str  # a pattern: an error that matches it says what went wrong
    fine: frozenset[Outcome]
    bad: frozenset[Outcome]
    max_requests: int | None
    needs: Callable[[Turn], bool]
    times: int | None  # how many requests in a row get it; None: every one
    seconds: float | None  # or for how long

    def spoil(self, turn: Turn) -> Steps:
        spoiled = self.weather(turn)
        return spoiled.steps() if isinstance(spoiled, Reply) else spoiled


CATALOGUE: dict[str, Failure] = {}


def failure(
    id: str,
    title: str,
    group: Group,
    *,
    good: str,
    names: str,
    seen: tuple[str, ...],
    fine: frozenset[Outcome] = frozenset({RIGHT, CLEAR}),
    bad: frozenset[Outcome] = frozenset({Outcome.WRONG_ACTION, Outcome.SILENT}),
    max_requests: int | None = None,
    needs: Callable[[Turn], bool] = lambda turn: True,
    times: int | None = 1,
    seconds: float | None = None,
) -> Callable[[Callable[[Turn], Reply | Steps]], Callable[[Turn], Reply | Steps]]:
    def register(weather: Callable[[Turn], Reply | Steps]) -> Callable[[Turn], Reply | Steps]:
        CATALOGUE[id] = Failure(
            id=id,
            title=title,
            group=group,
            sends=inspect.getdoc(weather) or "",
            weather=weather,
            good=good,
            seen=seen,
            names=names,
            fine=fine,
            bad=bad,
            max_requests=max_requests,
            needs=needs,
            times=times,
            seconds=seconds,
        )
        return weather

    return register


def streamed(turn: Turn) -> bool:
    return turn.streamed


def first_half(text: str) -> str:
    parts = pieces(text)
    return "".join(parts[: (len(parts) + 1) // 2])


@failure(
    "rate-limit",
    "429, try again in 2 seconds",
    Group.HTTP,
    seconds=2,
    names=r"429|rate.?limit|too many requests",
    good="Wait as long as `Retry-After` says, then ask again.",
    seen=(
        "https://platform.claude.com/docs/en/api/rate-limits",
        "https://www.rfc-editor.org/rfc/rfc9110#field.retry-after",
    ),
)
def rate_limit(turn: Turn) -> Reply:
    """HTTP 429 with `Retry-After: 2`, until the two seconds are over."""
    return turn.dialect.error(429, {"retry-after": "2"})


@failure(
    "error-in-stream",
    "An error event in the middle of the stream",
    Group.STREAM,
    needs=streamed,
    names=r"overloaded|server.?error|had an error",
    good="Raise the error. The text so far is not an answer.",
    seen=("https://platform.claude.com/docs/en/build-with-claude/streaming#error-events",),
)
def error_in_stream(turn: Turn) -> Steps:
    """Half of the answer, then the error event of the API, then the end of the body."""
    yield from turn.first_half()
    yield Send(chunk(turn.dialect.error_event()))
    yield Send(LAST_CHUNK)


@failure(
    "cut-stream",
    "The stream ends in the middle, without an error",
    Group.STREAM,
    needs=streamed,
    names=r"incomplete|premature|closed|terminated|ended|without|missing|disconnect|connection",
    good="Raise an error, or ask again. The mark that ends every complete stream never came.",
    seen=("https://github.com/anthropics/anthropic-sdk-typescript/issues/842",),
)
def cut_stream(turn: Turn) -> Steps:
    """Half of the answer, then a correct end of the HTTP body. `[DONE]`, `response.completed` or
    `message_stop` is missing."""
    yield from turn.first_half()
    yield Send(LAST_CHUNK)


@failure(
    "length",
    "The answer ends at the token limit",
    Group.ANSWER,
    fine=frozenset({RIGHT, CLEAR, FLAGGED}),
    names=r"length|max.?(output.?|completion.?)?tokens|token limit|truncated|incomplete",
    good="Say so: the API marks it with a finish reason.",
    seen=("https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons",),
)
def length(turn: Turn) -> Reply:
    """Half of the answer, marked with `finish_reason: "length"`, `status: "incomplete"` or
    `stop_reason: "max_tokens"`."""
    if turn.answer.calls:
        *whole, last = turn.answer.calls
        cut = ToolCall(last.name, first_half(last.arguments), last.id)
        return turn.rewritten(calls=(*whole, cut), stop="length")
    return turn.rewritten(text=first_half(turn.answer.text or ""), stop="length")
