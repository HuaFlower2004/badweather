"""OpenAI chat completions, which most other providers and local servers speak too.

https://developers.openai.com/api/reference/resources/chat
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from badweather.dialects.base import (
    CREATED,
    Answer,
    Dialect,
    ToolCall,
    document,
    field_of,
    key_of,
    payload_of,
    pieces,
    sse,
    text_of,
)
from badweather.wire import Reply, Request

DONE = b"data: [DONE]\n\n"

# https://developers.openai.com/api/docs/guides/error-codes
ERRORS = {
    400: (
        "invalid_request_error",
        "context_length_exceeded",
        "This model's maximum context length is 128000 tokens. However, your messages resulted in "
        "130412 tokens. Please reduce the length of the messages.",
    ),
    401: (
        "invalid_request_error",
        "invalid_api_key",
        "Incorrect API key provided: sk-badwe***ther. You can find your API key at "
        "https://platform.openai.com/account/api-keys.",
    ),
    429: (
        "requests",
        "rate_limit_exceeded",
        "Rate limit reached for requests per min (RPM): Limit 3, Used 3, Requested 1.",
    ),
    500: (
        "server_error",
        None,
        "The server had an error while processing your request. Sorry about that!",
    ),
    503: (
        "service_unavailable_error",
        "server_is_overloaded",
        "The model is temporarily overloaded. Please try again later.",
    ),
}


class Chat(Dialect):
    name = "OpenAI chat completions"
    path = "/chat/completions"
    stops = {"end": "stop", "tools": "tool_calls", "length": "length", "filter": "content_filter"}
    overloaded = 503
    # Azure begins every stream with this one. It has no choices.
    # https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/content-streaming
    extra_event = sse(
        {
            "id": "",
            "object": "",
            "created": 0,
            "model": "",
            "prompt_filter_results": [{"prompt_index": 0, "content_filter_results": {}}],
            "choices": [],
            "usage": None,
        }
    )
    extra_event_at = 0

    def document(self, answer: Answer, request: Request) -> dict[str, Any]:
        message: dict[str, Any] = {
            "role": "assistant",
            "content": answer.text,
            "refusal": None,
            "annotations": [],
        }
        if answer.calls:
            message["tool_calls"] = [
                {
                    "id": f"call_{key_of(request)}_{index}",
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments},
                }
                for index, call in enumerate(answer.calls)
            ]
        choice = {
            "index": 0,
            "message": message,
            "logprobs": None,
            "finish_reason": self.stops.get(answer.stop, answer.stop),
        }
        return {
            **_envelope("chat.completion", request),
            "choices": [choice],
            "usage": _usage(answer),
        }

    def events(self, answer: Answer, request: Request) -> Iterator[bytes]:
        envelope = _envelope("chat.completion.chunk", request)
        with_usage = bool((field_of(request, "stream_options") or {}).get("include_usage"))
        if with_usage:
            envelope["usage"] = None

        def event(delta: dict[str, Any], finish_reason: str | None = None) -> bytes:
            choice = {
                "index": 0,
                "delta": delta,
                "logprobs": None,
                "finish_reason": finish_reason,
            }
            return sse({**envelope, "choices": [choice]})

        yield event({"role": "assistant", "content": None if answer.text is None else ""})
        for piece in pieces(answer.text or ""):
            yield event({"content": piece})
        for index, call in enumerate(answer.calls):
            id = f"call_{key_of(request)}_{index}"
            opening = {"index": index, "id": id, "type": "function"}
            yield event(
                {"tool_calls": [{**opening, "function": {"name": call.name, "arguments": ""}}]}
            )
            for piece in pieces(call.arguments):
                yield event({"tool_calls": [{"index": index, "function": {"arguments": piece}}]})
        yield event({}, self.stops.get(answer.stop, answer.stop))
        if with_usage:
            yield sse({**envelope, "choices": [], "usage": _usage(answer)})
        yield DONE

    def read(self, reply: Reply) -> Answer:
        payloads = [payload_of(event) for event in reply.events or ()]
        if reply.events is None:
            payloads = [Request("", "", {}, reply.body).json or {}]
        text: list[str] = []
        calls: dict[int, dict[str, str]] = {}
        stop = None
        for choice in (c for p in payloads for c in p.get("choices") or []):
            message = choice.get("message") or choice.get("delta") or {}
            if message.get("content"):
                text.append(message["content"])
            for position, part in enumerate(message.get("tool_calls") or []):
                call = calls.setdefault(part.get("index", position), {"name": "", "arguments": ""})
                function = part.get("function") or {}
                call["name"] += function.get("name") or ""
                call["arguments"] += function.get("arguments") or ""
            stop = choice.get("finish_reason") or stop
        names = {theirs: ours for ours, theirs in self.stops.items()}
        return Answer(
            text="".join(text) or None,
            calls=tuple(ToolCall(**call) for call in calls.values()),
            stop=names.get(stop or "stop", stop or "end"),
        )

    def error(self, status: int, headers: Mapping[str, str] | None = None) -> Reply:
        kind, code, message = ERRORS[status]
        error = {"message": message, "type": kind, "param": None, "code": code}
        return document({"error": error}, status, headers)

    def error_event(self) -> bytes:
        kind, code, message = ERRORS[500]
        return sse({"error": {"message": message, "type": kind, "param": None, "code": code}})

    def is_delta(self, event: Mapping[str, Any]) -> bool:
        deltas = [choice.get("delta") or {} for choice in event.get("choices") or []]
        calls = [call for delta in deltas for call in delta.get("tool_calls") or []]
        return any(delta.get("content") for delta in deltas) or any(
            (call.get("function") or {}).get("arguments") for call in calls
        )

    def tools(self, request: Request) -> frozenset[str]:
        if field_of(request, "tool_choice") == "none":
            return frozenset()
        tools = field_of(request, "tools") or []
        return frozenset((tool.get("function") or {}).get("name", "") for tool in tools)

    def tool_results(self, request: Request) -> list[str]:
        messages = field_of(request, "messages") or []
        return [text_of(m.get("content")) for m in messages if m.get("role") == "tool"]


def _envelope(kind: str, request: Request) -> dict[str, Any]:
    return {
        "id": f"chatcmpl-{key_of(request)}",
        "object": kind,
        "created": CREATED,
        "model": field_of(request, "model", "gpt-5"),
        "service_tier": "default",
        "system_fingerprint": None,
    }


def _usage(answer: Answer) -> dict[str, Any]:
    written = len(pieces(answer.text or "")) + sum(len(pieces(c.arguments)) for c in answer.calls)
    return {
        "prompt_tokens": 20,
        "completion_tokens": written,
        "total_tokens": 20 + written,
        "prompt_tokens_details": {"cached_tokens": 0, "audio_tokens": 0},
        "completion_tokens_details": {"reasoning_tokens": 0, "audio_tokens": 0},
    }
