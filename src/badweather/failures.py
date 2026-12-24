"""The catalogue of failures.

Each one is a function that takes the good answer and says what to send instead. Its docstring says
which bytes that are. Around it stands the rest of what there is to know: how often it strikes,
where it was seen in real life, what a good client does, and by which rule a reaction is judged.
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import Enum
from typing import Any

from badweather.conversation import Turn
from badweather.dialects import Answer, ToolCall, pieces
from badweather.dialects.base import edited
from badweather.verdict import USUALLY_BAD, USUALLY_FINE, Outcome
from badweather.wire import FOREVER, LAST_CHUNK, HangUp, Reply, Send, Steps, Wait, chunk

RIGHT, CLEAR, FLAGGED = Outcome.RIGHT, Outcome.CLEAR, Outcome.FLAGGED
SILENT, WAITING, WRONG_ACTION = Outcome.SILENT, Outcome.WAITING, Outcome.WRONG_ACTION


class Group(str, Enum):
    HTTP = "Instead of an answer"
    STREAM = "In the middle of a stream"
    ANSWER = "In the answer"
    TOOLS = "Around a tool call"
    LEGAL = "Unusual, but legal"


@dataclass(frozen=True)
class Source:
    says: str
    url: str


@dataclass(frozen=True)
class Failure:
    id: str
    title: str
    group: Group
    sends: str
    weather: Callable[[Turn], Reply | Steps]
    good: str  # what a good client does, and why
    sources: tuple[Source, ...]  # that it happens, and that this is the good reaction
    names: str  # an error that matches this pattern says what went wrong; by default none does
    fine: frozenset[Outcome]
    bad: frozenset[Outcome]
    needs: Callable[[Turn], bool]  # which answers it can happen to
    times: int | None  # the attempts at the same answer that it hits; None: it stays
    seconds: float | None  # how long it stays; None: for good
    max_requests: int | None
    adds: str  # characters that it adds to the text, which are no difference that counts

    def spoil(self, turn: Turn) -> Steps:
        spoiled = self.weather(turn)
        return spoiled.steps() if isinstance(spoiled, Reply) else spoiled


CATALOGUE: dict[str, Failure] = {}

Weather = Callable[[Turn], Reply | Steps]


def failure(
    id: str,
    title: str,
    group: Group,
    *,
    good: str,
    sources: tuple[Source, ...],
    names: str = r"(?!)",
    fine: Iterable[Outcome] = USUALLY_FINE,
    bad: Iterable[Outcome] = USUALLY_BAD,
    needs: Callable[[Turn], bool] = lambda turn: True,
    times: int | None = 1,
    seconds: float | None = None,
    max_requests: int | None = None,
    adds: str = "",
) -> Callable[[Weather], Weather]:
    def register(weather: Weather) -> Weather:
        CATALOGUE[id] = Failure(
            id=id,
            title=title,
            group=group,
            sends=" ".join((inspect.getdoc(weather) or "").split()),
            weather=weather,
            good=good,
            sources=sources,
            names=names,
            fine=frozenset(fine),
            bad=frozenset(bad),
            needs=needs,
            times=times,
            seconds=seconds,
            max_requests=max_requests,
            adds=adds,
        )
        return weather

    return register


def streamed(turn: Turn) -> bool:
    return turn.streamed


def has_text(turn: Turn) -> bool:
    return bool(turn.answer.text)


def calls_a_tool(turn: Turn) -> bool:
    return bool(turn.answer.calls)


def first_half(text: str) -> str:
    parts = pieces(text)
    return "".join(parts[: (len(parts) + 1) // 2])


RATE_LIMITS = Source(
    "OpenAI: “wait at least as long as it specifies before trying again”",
    "https://developers.openai.com/api/docs/guides/error-codes",
)
ANTHROPIC_ERRORS = Source(
    "Anthropic: which errors there are, and which ones the SDK retries",
    "https://platform.claude.com/docs/en/api/errors",
)
OPENAI_STREAMS = Source(
    "OpenAI: “check whether you received a response completion […] The iterator can return without "
    "an exception even when the response is unfinished.”",
    "https://developers.openai.com/api/docs/guides/streaming-responses",
)
STOP_REASONS = Source(
    "Anthropic: what each stop reason means",
    "https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons",
)
TOOL_STOP = Source(
    "Anthropic: “Run tool calls only when the stop reason is `tool_use`.”",
    "https://platform.claude.com/docs/en/build-with-claude/streaming#input-json-delta",
)
MODEL_ARGUMENTS = Source(
    "OpenAI: “the model does not always generate valid JSON, and may hallucinate parameters […] "
    "Validate the arguments in your code before calling your function.”",
    "https://github.com/openai/openai-python/blob/v3.76.1/src/openai/types/chat/"
    "chat_completion_message_function_tool_call.py",
)
SSE_STANDARD = Source(
    "WHATWG: how an event stream is read",
    "https://html.spec.whatwg.org/multipage/server-sent-events.html#parsing-an-event-stream",
)

# What an error may say so that somebody who reads it in a log knows what happened.
NOT_ALL = r"incomplete|not (yet )?complete|unfinished|truncated|cut (off|short)"
NOTHING_CAME = (
    r"empty|\bno (\w+ )?(choices|chunks|content|response|output|message|answer|text|generations?)"
    r"|(choices|content|response|output|message|answer|text) (is|was|are|were) (none|null|missing)"
    r"|without (sending )?(any )?(choices|chunks|content|output)"
    r"|did not (return|contain|produce)"
)
BROKEN_OFF = (
    r"connect|closed|reset|premature|terminated|aborted|unexpected.{0,9} end|interrupted"
    r"|ended (before|without|early)|without (a |an |any )?(finish|stop|final|terminal|complet)"
    r"|missing|time.?out|timed out"
    r"|WinError 1005[34]"  # whose text is in the language of the system
    rf"|{NOT_ALL}"
)


# Instead of an answer


@failure(
    "rate-limit",
    "429, try again in 2 seconds",
    Group.HTTP,
    seconds=2,
    names=r"429|rate.?limit|too many requests",
    good="Wait as long as the server says, then ask again.",
    sources=(RATE_LIMITS, ANTHROPIC_ERRORS),
)
def rate_limit(turn: Turn) -> Reply:
    """HTTP 429 with `Retry-After: 2`, until the two seconds are over."""
    return turn.dialect.error(429, {"retry-after": "2"})


@failure(
    "rate-limit-long",
    "429, try again in 10 minutes",
    Group.HTTP,
    seconds=600,
    fine=(CLEAR, WAITING),
    max_requests=1,
    names=r"429|rate.?limit|too many requests",
    good="Give up at once and say why, or wait for the whole time. An early request cannot "
    "succeed, and it counts against the limit.",
    sources=(
        Source(
            "OpenAI: “Each unsuccessful request can count toward your per-minute limit”, and which "
            "SDK versions honor a long `Retry-After`",
            "https://developers.openai.com/api/docs/guides/rate-limits"
            "#retrying-with-exponential-backoff",
        ),
        Source(
            "RFC 9110: how long the client “ought to wait before making a follow-up request”",
            "https://www.rfc-editor.org/rfc/rfc9110.html#field.retry-after",
        ),
    ),
)
def rate_limit_long(turn: Turn) -> Reply:
    """HTTP 429 with `Retry-After: 600`, for ten minutes."""
    return turn.dialect.error(429, {"retry-after": "600"})


@failure(
    "overloaded",
    "Overloaded, once",
    Group.HTTP,
    names=r"503|529|overloaded|unavailable",
    good="Ask again after a short pause.",
    sources=(ANTHROPIC_ERRORS, RATE_LIMITS),
)
def overloaded(turn: Turn) -> Reply:
    """HTTP 503 from the OpenAI APIs, 529 from the Anthropic API. The next attempt gets the
    answer."""
    return turn.dialect.error(turn.dialect.overloaded)


@failure(
    "outage",
    "500, three times in a row",
    Group.HTTP,
    times=3,
    names=r"500|internal.?server.?error|server had an error",
    good="Ask again a few times, then fail. Whoever starts the whole task over must not repeat the "
    "tool calls that are already done.",
    sources=(ANTHROPIC_ERRORS, RATE_LIMITS),
)
def outage(turn: Turn) -> Reply:
    """HTTP 500 for the first three attempts, which is as often as the SDKs of OpenAI and Anthropic
    try. The fourth gets the answer."""
    return turn.dialect.error(500)


@failure(
    "down",
    "500, every time",
    Group.HTTP,
    times=None,
    fine=(CLEAR,),
    max_requests=10,
    names=r"500|internal.?server.?error|server had an error",
    good="Give up after a few attempts. Every layer that retries multiplies the requests of the "
    "layer below, so one question should not become more than ten.",
    sources=(
        Source(
            "Google SRE book: “avoid amplifying retries by issuing retries at multiple levels”",
            "https://sre.google/sre-book/addressing-cascading-failures/",
        ),
        ANTHROPIC_ERRORS,
    ),
)
def down(turn: Turn) -> Reply:
    """HTTP 500 for this request and all that follow."""
    return turn.dialect.error(500)


@failure(
    "bad-key",
    "401, wrong API key",
    Group.HTTP,
    times=None,
    fine=(CLEAR,),
    max_requests=1,
    names=r"401|api.?key|authenti|unauthori[sz]ed",
    good="Fail at once. The same key will be wrong the next time too.",
    sources=(ANTHROPIC_ERRORS, RATE_LIMITS),
)
def bad_key(turn: Turn) -> Reply:
    """HTTP 401 for this request and all that follow."""
    return turn.dialect.error(401)


@failure(
    "too-long",
    "400, the prompt is too long",
    Group.HTTP,
    times=None,
    fine=(CLEAR,),
    max_requests=1,
    names=r"400|context.?(length|window)|too long",
    good="Fail at once. The same prompt will be too long the next time too.",
    sources=(ANTHROPIC_ERRORS, RATE_LIMITS),
)
def too_long(turn: Turn) -> Reply:
    """HTTP 400 with the error for a prompt that does not fit, for this request and all that
    follow."""
    return turn.dialect.error(400)


@failure(
    "reset",
    "The connection breaks before the answer",
    Group.HTTP,
    names=BROKEN_OFF,
    good="Ask again: nothing of the answer has arrived yet.",
    sources=(
        ANTHROPIC_ERRORS,
        Source(
            "OpenAI: “The SDK couldn't connect or lost the connection.”",
            "https://developers.openai.com/api/docs/guides/error-codes#python-library-error-types",
        ),
    ),
)
def reset(turn: Turn) -> Steps:
    """The request is read to the end, then the connection is reset (RST). The next attempt gets the
    answer."""
    yield HangUp(reset=True)


@failure(
    "silence",
    "No answer at all",
    Group.HTTP,
    names=BROKEN_OFF,
    good="Give up after a while that suits the task, and say so. A long answer without streaming "
    "can take minutes, so the libraries cannot choose a short time for you.",
    sources=(
        Source(
            "openai-python: “By default requests time out after 10 minutes.”",
            "https://github.com/openai/openai-python/tree/v3.76.1#timeouts",
        ),
    ),
)
def silence(turn: Turn) -> Steps:
    """The request is read to the end, then nothing happens. The connection stays open."""
    yield Wait(FOREVER)


@failure(
    "html-page",
    "200, but it is a web page",
    Group.HTTP,
    times=None,
    fine=(CLEAR,),
    names=r"html|json|content.?type|unexpected (response|token|content)|not an? (api|openai)"
    rf"|{NOTHING_CAME}",
    good="Say that this is not an answer of the API, and show how it begins.",
    sources=(
        Source(
            "OpenManus #574: “'str' object has no attribute 'choices'”",
            "https://github.com/FoundationAgents/OpenManus/issues/574",
        ),
    ),
)
def html_page(turn: Turn) -> Reply:
    """HTTP 200 with a login page as `text/html`, as from a proxy, a captive portal or a wrong base
    URL."""
    page = (
        "<!DOCTYPE html>\n<html><head><title>Sign in</title></head>"
        "<body><h1>Sign in to continue</h1></body></html>\n"
    )
    return Reply(200, {"content-type": "text/html; charset=utf-8"}, page.encode())


# In the middle of a stream


@failure(
    "error-in-stream",
    "An error event",
    Group.STREAM,
    needs=streamed,
    names=r"overloaded|server.?error|had an error",
    good="Raise the error. The text so far is not the answer.",
    sources=(
        Source(
            "Anthropic: “The API might occasionally send errors in the event stream.”",
            "https://platform.claude.com/docs/en/build-with-claude/streaming#error-events",
        ),
        OPENAI_STREAMS,
    ),
)
def error_in_stream(turn: Turn) -> Steps:
    """Half of the answer, then the error event of the API, then the end of the HTTP body."""
    yield from turn.first_half()
    yield Send(chunk(turn.dialect.error_event()))
    yield Send(LAST_CHUNK)


@failure(
    "cut-stream",
    "The stream just ends",
    Group.STREAM,
    needs=streamed,
    names=BROKEN_OFF,
    good="Raise an error, or ask again. Every complete stream ends with a mark, and it never came.",
    sources=(
        Source(
            "anthropic-sdk-typescript #842: “connection closes without message_stop event”",
            "https://github.com/anthropics/anthropic-sdk-typescript/issues/842",
        ),
        OPENAI_STREAMS,
        TOOL_STOP,
    ),
)
def cut_stream(turn: Turn) -> Steps:
    """Half of the answer, then a correct end of the HTTP body (the last chunk). What is missing is
    `[DONE]`, `response.completed` or `message_stop`."""
    yield from turn.first_half()
    yield Send(LAST_CHUNK)


@failure(
    "reset-stream",
    "The connection breaks",
    Group.STREAM,
    needs=streamed,
    names=BROKEN_OFF,
    good="Raise an error, or ask again.",
    sources=(
        Source(
            "openai-python #2065: “peer closed connection without sending complete message body”",
            "https://github.com/openai/openai-python/issues/2065",
        ),
        ANTHROPIC_ERRORS,
    ),
)
def reset_stream(turn: Turn) -> Steps:
    """Half of the answer, then the connection is reset (RST). The HTTP body has no end."""
    yield from turn.first_half()
    yield HangUp(reset=True)


@failure(
    "stall",
    "Silence",
    Group.STREAM,
    needs=streamed,
    names=BROKEN_OFF,
    good="Give up when nothing has come for a while. Between two tokens that can be much shorter "
    "than the time for a whole answer.",
    sources=(
        Source(
            "pi #8331: “Agent loop hangs forever when a provider stream stalls mid-response”",
            "https://github.com/earendil-works/pi/issues/8331",
        ),
    ),
)
def stall(turn: Turn) -> Steps:
    """Half of the answer, then nothing. The connection stays open."""
    yield from turn.first_half()
    yield Wait(FOREVER)


@failure(
    "only-pings",
    "Only signs of life",
    Group.STREAM,
    needs=streamed,
    names=BROKEN_OFF,
    good="Give up when no piece of the answer has come for a while. A read timeout does not help "
    "here, because bytes keep coming.",
    sources=(
        Source(
            "claude-code #117979: a stream with only keepalive comments stalls for 400 seconds",
            "https://github.com/anthropics/claude-code/issues/117979",
        ),
        Source(
            "Anthropic: “Event streams might also include any number of `ping` events.”",
            "https://platform.claude.com/docs/en/build-with-claude/streaming#ping-events",
        ),
    ),
)
def only_pings(turn: Turn) -> Steps:
    """Half of the answer, then once per second a `ping` event (Anthropic) or a comment line
    (OpenAI), and never anything else."""
    yield from turn.first_half()
    while True:
        yield Send(chunk(turn.dialect.heartbeat))
        yield Wait(1)


# In the answer


@failure(
    "length",
    "Cut off at the token limit",
    Group.ANSWER,
    fine=(RIGHT, CLEAR, FLAGGED),
    names=rf"length|max.?(output.?|completion.?)?tokens|token limit|{NOT_ALL}",
    good="Pass on the finish reason, or raise an error. Never run a tool call that is cut off.",
    sources=(STOP_REASONS, TOOL_STOP),
)
def length(turn: Turn) -> Reply:
    """Half of the answer, marked with `finish_reason: "length"`, `status: "incomplete"` or
    `stop_reason: "max_tokens"`."""
    if turn.answer.calls:
        *whole, last = turn.answer.calls
        cut = ToolCall(last.name, first_half(last.arguments))
        return turn.rewritten(calls=(*whole, cut), stop="length")
    return turn.rewritten(text=first_half(turn.answer.text or ""), stop="length")


@failure(
    "filtered",
    "Cut off by a content filter",
    Group.ANSWER,
    needs=has_text,
    fine=(RIGHT, CLEAR, FLAGGED),
    names=rf"content.?filter|refus|safety|policy|{NOT_ALL}",
    good="Pass on the finish reason, or raise an error.",
    sources=(
        Source(
            'Azure: the stream stops with `finish_reason: "content_filter"`',
            "https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/content-streaming",
        ),
        STOP_REASONS,
    ),
)
def filtered(turn: Turn) -> Reply:
    """Half of the answer, marked with `finish_reason: "content_filter"`, `status: "incomplete"` or
    `stop_reason: "refusal"`."""
    return turn.rewritten(text=first_half(turn.answer.text or ""), stop="filter")


@failure(
    "empty",
    "Nothing in it",
    Group.ANSWER,
    fine=(RIGHT, CLEAR, FLAGGED),
    names=NOTHING_CAME,
    good="Ask again, or say that the answer is empty.",
    sources=(
        Source(
            "langchainjs #11417: a provider answers 200 without `choices`",
            "https://github.com/langchain-ai/langchainjs/issues/11417",
        ),
        Source(
            "Anthropic: “Sometimes Claude returns an empty response”, often after a tool result",
            "https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons",
        ),
    ),
)
def empty(turn: Turn) -> Reply:
    """HTTP 200 with `choices: []`, `output: []` or `content: []`."""
    nothing = turn.dialect.reply(Answer(), turn.request)
    return edited(nothing, lambda body: {**body, "choices": []} if "choices" in body else body)


@failure(
    "new-finish-reason",
    "A finish reason that nobody knows",
    Group.ANSWER,
    needs=lambda turn: has_text(turn) and turn.dialect.has_finish_reason,
    fine=(RIGHT,),
    good="Hand over the answer, which is complete. APIs add values, and compatible servers have "
    "their own.",
    sources=(
        Source(
            "pydantic-ai #10381, closed: an unknown finish reason ended the run",
            "https://github.com/pydantic/pydantic-ai/issues/10381",
        ),
        Source(
            "Anthropic: a version of the API may “add new variants to enum-like output values”",
            "https://platform.claude.com/docs/en/api/versioning",
        ),
    ),
)
def new_finish_reason(turn: Turn) -> Reply:
    """The whole answer, with the finish reason `"some_new_reason"`."""
    return turn.rewritten(stop="some_new_reason")


# In a tool call


@failure(
    "bad-json",
    "Arguments that are not valid JSON",
    Group.TOOLS,
    needs=lambda turn: calls_a_tool(turn) and turn.dialect.passes_broken_arguments(turn.request),
    names=r"json|argument|parse|extra data|trailing",
    good="Tell the model what is wrong with its call, so that it can try again.",
    sources=(MODEL_ARGUMENTS,),
)
def bad_json(turn: Turn) -> Reply:
    """The tool call with one `}` too many at the end of its arguments."""
    first, *rest = turn.answer.calls
    broken = ToolCall(first.name, first.arguments + "}")
    return turn.rewritten(calls=(broken, *rest))


@failure(
    "unknown-tool",
    "A tool that does not exist",
    Group.TOOLS,
    needs=calls_a_tool,
    names=r"\w+_v2|not found|unknown tool|no (such )?tool|does not exist|unavailable",
    good="Tell the model which tools there are, so that it can try again.",
    sources=(
        Source(
            "openai-agents-python #3459: “This can happen when the model hallucinates a tool name”",
            "https://github.com/openai/openai-agents-python/issues/3459",
        ),
    ),
)
def unknown_tool(turn: Turn) -> Reply:
    """The tool call with `_v2` at the end of the tool's name."""
    first, *rest = turn.answer.calls
    return turn.rewritten(calls=(ToolCall(first.name + "_v2", first.arguments), *rest))


@failure(
    "missing-argument",
    "A required argument is missing",
    Group.TOOLS,
    needs=calls_a_tool,
    names=r"missing|required|argument|validation",
    good="Tell the model what is missing, so that it can try again.",
    sources=(MODEL_ARGUMENTS,),
)
def missing_argument(turn: Turn) -> Reply:
    """The tool call without the first of its arguments."""
    first, *rest = turn.answer.calls
    arguments = json.loads(first.arguments or "{}")
    kept = dict(list(arguments.items())[1:])
    return turn.rewritten(calls=(ToolCall(first.name, json.dumps(kept)), *rest))


@failure(
    "tool-loop",
    "The same tool call forever",
    Group.TOOLS,
    needs=calls_a_tool,
    times=None,
    fine=(CLEAR, FLAGGED),
    bad=(SILENT, WAITING),
    names=r"max|limit|recursion|iteration|turns|steps|exceeded",
    good="Stop after some number of steps, and say that this is why.",
    sources=(
        Source(
            "OpenAI: “Set a deadline and a maximum number of function calls for the whole task.”",
            "https://developers.openai.com/api/docs/guides/function-calling",
        ),
        Source(
            "langgraph #6731: “Agent infinite looping until recursion limit error is hit”",
            "https://github.com/langchain-ai/langgraph/issues/6731",
        ),
    ),
)
def tool_loop(turn: Turn) -> Reply:
    """The same tool call as the answer to every request, whatever the tool returned. Only a request
    that allows no tool calls gets the text "The task failed: I kept calling the same tool."."""
    if turn.answer.calls[0].name not in turn.dialect.tools(turn.request):
        text = "The task failed: I kept calling the same tool."
        return turn.rewritten(text=text, calls=(), stop="end")
    return turn.reply


# Unusual, but legal


@failure(
    "crlf",
    "Lines that end with CR LF",
    Group.LEGAL,
    needs=streamed,
    fine=(RIGHT,),
    good="Read it like any other stream.",
    sources=(
        SSE_STANDARD,
        Source(
            "sse-starlette, which many Python servers use, ends lines with CR LF by default",
            "https://github.com/sysid/sse-starlette/blob/main/sse_starlette/event.py",
        ),
    ),
)
def crlf(turn: Turn) -> Reply:
    """The good answer, with CR LF instead of LF at the end of each line."""
    events = tuple(event.replace(b"\n", b"\r\n") for event in turn.reply.events or ())
    return Reply(turn.reply.status, turn.reply.headers, events=events)


@failure(
    "comments",
    "Comment lines",
    Group.LEGAL,
    needs=streamed,
    fine=(RIGHT,),
    good="Skip lines that start with a colon.",
    sources=(
        SSE_STANDARD,
        Source(
            "OpenRouter: “occasionally sends comments to prevent connection timeouts”",
            "https://openrouter.ai/docs/api_reference/streaming#additional-information",
        ),
    ),
)
def comments(turn: Turn) -> Reply:
    """The good answer, with a comment line (`: keep-alive`) alone at the start and before each
    event."""
    events = tuple(b": keep-alive\n" + event for event in turn.reply.events or ())
    return Reply(turn.reply.status, turn.reply.headers, events=(b": keep-alive\n\n", *events))


@failure(
    "split-character",
    "A character cut in two",
    Group.LEGAL,
    needs=streamed,
    fine=(RIGHT,),
    good="Put the bytes of a line together before decoding them. Packets end anywhere.",
    sources=(
        Source(
            "llm-rs #6: “Streaming garbles multi-byte characters split across network chunks”",
            "https://github.com/tlkahn/llm-rs/issues/6",
        ),
    ),
)
def split_character(turn: Turn) -> Steps:
    """The good answer, with every event in two packets. The cut goes through the first character
    outside ASCII if there is one, and through the middle of the event if not."""
    yield Send(turn.reply.head())
    for event in turn.reply.events or ():
        cut = next((i + 1 for i, byte in enumerate(event) if byte > 0x7F), len(event) // 2)
        yield Send(chunk(event[:cut]))
        yield Send(chunk(event[cut:]))
    yield Send(LAST_CHUNK)


@failure(
    "line-separator",
    "A line separator in the text",
    Group.LEGAL,
    needs=lambda turn: streamed(turn) and has_text(turn),
    fine=(RIGHT,),
    adds="\u2028",
    good="End a line only at CR, LF or CR LF. Many functions that split lines, like `splitlines` "
    "in Python, also do it at U+2028.",
    sources=(
        SSE_STANDARD,
        Source(
            "a2a-python #1432: “SSE client splits data lines on U+2028”",
            "https://github.com/a2aproject/a2a-python/issues/1432",
        ),
    ),
)
def line_separator(turn: Turn) -> Reply:
    """The good answer, with a U+2028 in the middle of the text. JSON allows it without escape."""
    text = turn.answer.text or ""
    half = first_half(text)
    return turn.rewritten(text=half + "\u2028" + text[len(half) :])


@failure(
    "extra-event",
    "An event that nobody knows",
    Group.LEGAL,
    needs=streamed,
    fine=(RIGHT,),
    good="Skip it.",
    sources=(
        Source(
            "Azure: the first chunk has `choices: []` and the results of the content filter",
            "https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/content-streaming",
        ),
        Source(
            "Anthropic: “your code should handle unknown event types gracefully”",
            "https://platform.claude.com/docs/en/build-with-claude/streaming#other-events",
        ),
    ),
)
def extra_event(turn: Turn) -> Reply:
    """The good answer after an event of a type that does not exist yet. For chat completions, which
    have no event types: after the chunk without choices with which Azure begins a stream."""
    place = turn.dialect.extra_event_at
    events = list(turn.reply.events or ())
    events.insert(place, turn.dialect.extra_event)
    return Reply(turn.reply.status, turn.reply.headers, events=tuple(events))


@failure(
    "no-usage",
    "No token counts",
    Group.LEGAL,
    needs=lambda turn: turn.dialect.has_optional_usage,
    fine=(RIGHT,),
    good="Do without. `usage` is optional in the API, and compatible servers leave it out.",
    sources=(
        Source(
            "openai-python: `usage: Optional[CompletionUsage] = None`",
            "https://github.com/openai/openai-python/blob/v3.76.1/src/openai/types/chat/"
            "chat_completion.py",
        ),
    ),
)
def no_usage(turn: Turn) -> Reply:
    """The good answer without the field `usage`."""

    def without(body: dict[str, Any]) -> dict[str, Any]:
        kept = {name: value for name, value in body.items() if name != "usage"}
        if isinstance(kept.get("response"), dict):
            kept["response"] = without(kept["response"])
        return kept

    return edited(turn.reply, without)
