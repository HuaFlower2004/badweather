"""Anthropic messages. https://platform.claude.com/docs/en/build-with-claude/streaming"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import Any

from badweather.dialects.base import (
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

ERRORS = {
    400: ("invalid_request_error", "prompt is too long: 208310 tokens > 200000 maximum"),
    401: ("authentication_error", "invalid x-api-key"),
    429: (
        "rate_limit_error",
        "This request would exceed your organization's rate limit of 50 requests per minute.",
    ),
    500: ("api_error", "Internal server error"),
    529: ("overloaded_error", "Overloaded"),
}


class Messages(Dialect):
    name = "Anthropic messages"
    path = "/messages"
    stops = {"end": "end_turn", "tools": "tool_use", "length": "max_tokens", "filter": "refusal"}
    overloaded = 529
    heartbeat = sse({"type": "ping"}, "ping")
    extra_event = sse({"type": "message_weather", "weather": "bad"}, "message_weather")
    has_optional_usage = False

    def document(self, answer: Answer, request: Request) -> dict[str, Any]:
        blocks: list[dict[str, Any]] = []
        if answer.text is not None:
            blocks.append({"type": "text", "text": answer.text})
        for index, call in enumerate(answer.calls):
            tool = {"type": "tool_use", "id": f"toolu_{key_of(request)}_{index}", "name": call.name}
            blocks.append({**tool, "input": json.loads(whole_pairs(call.arguments))})
        return {
            **self._envelope(request),
            "content": blocks,
            "stop_reason": self.stops.get(answer.stop, answer.stop),
            "usage": _usage(answer),
        }

    def events(self, answer: Answer, request: Request) -> Iterator[bytes]:
        def event(kind: str, **fields: Any) -> bytes:
            return sse({"type": kind, **fields}, kind)

        def block(
            index: int, start: dict[str, Any], deltas: list[dict[str, Any]]
        ) -> Iterator[bytes]:
            yield event("content_block_start", index=index, content_block=start)
            for delta in deltas:
                yield event("content_block_delta", index=index, delta=delta)
            yield event("content_block_stop", index=index)

        usage = _usage(answer)
        message = {**self._envelope(request), "usage": {**usage, "output_tokens": 1}}
        yield event("message_start", message=message)
        index = 0
        if answer.text is not None:
            deltas = [{"type": "text_delta", "text": piece} for piece in pieces(answer.text)]
            yield from block(index, {"type": "text", "text": ""}, deltas)
            index += 1
        yield event("ping")
        for call in answer.calls:
            id = f"toolu_{key_of(request)}_{index}"
            start = {"type": "tool_use", "id": id, "name": call.name, "input": {}}
            arguments = call.arguments
            if not self._eager(request, call.name):
                arguments = whole_pairs(arguments, close=False)
            deltas = [{"type": "input_json_delta", "partial_json": p} for p in pieces(arguments)]
            yield from block(index, start, deltas)
            index += 1
        stop = {"stop_reason": self.stops.get(answer.stop, answer.stop), "stop_sequence": None}
        yield event("message_delta", delta=stop, usage={"output_tokens": usage["output_tokens"]})
        yield event("message_stop")

    def read(self, reply: Reply) -> Answer:
        text: list[str] = []
        calls: dict[int, dict[str, str]] = {}
        stop = None
        if reply.events is None:
            message = Request("", "", {}, reply.body).json or {}
            stop = message.get("stop_reason")
            for index, block in enumerate(message.get("content") or []):
                if block.get("type") == "text":
                    text.append(block["text"])
                elif block.get("type") == "tool_use":
                    arguments = json.dumps(block["input"], ensure_ascii=False)
                    calls[index] = {
                        "name": block["name"],
                        "arguments": arguments,
                    }
        for event in map(payload_of, reply.events or ()):
            block, delta = event.get("content_block") or {}, event.get("delta") or {}
            if block.get("type") == "tool_use":
                calls[event["index"]] = {"name": block["name"], "arguments": ""}
            elif delta.get("type") == "text_delta":
                text.append(delta["text"])
            elif delta.get("type") == "input_json_delta" and event["index"] in calls:
                calls[event["index"]]["arguments"] += delta["partial_json"]
            stop = delta.get("stop_reason") or stop
        names = {theirs: ours for ours, theirs in self.stops.items()}
        return Answer(
            text="".join(text) or None,
            calls=tuple(
                ToolCall(**{**c, "arguments": c["arguments"] or "{}"}) for c in calls.values()
            ),
            stop=names.get(stop or "end_turn", stop or "end"),
        )

    def error(self, status: int, headers: Mapping[str, str] | None = None) -> Reply:
        kind, message = ERRORS[status]
        error = {"type": "error", "error": {"type": kind, "message": message}}
        return document({**error, "request_id": "req_badweather"}, status, headers)

    def error_event(self) -> bytes:
        kind, message = ERRORS[529]
        return sse({"type": "error", "error": {"type": kind, "message": message}}, "error")

    def is_delta(self, event: Mapping[str, Any]) -> bool:
        return event.get("type") == "content_block_delta"

    def tools(self, request: Request) -> frozenset[str]:
        if (field_of(request, "tool_choice") or {}).get("type") == "none":
            return frozenset()
        thread = field_of(request, "thread") or {}
        if thread.get("type") == "continue":
            _, *tools = str(thread.get("previous_message_id")).split(".")
            return frozenset(tools)
        return frozenset(tool.get("name", "") for tool in field_of(request, "tools") or [])

    def tool_results(self, request: Request) -> list[str]:
        messages = field_of(request, "messages") or []
        contents = [m.get("content") for m in messages if isinstance(m.get("content"), list)]
        blocks = [block for content in contents for block in content]
        return [text_of(b.get("content")) for b in blocks if b.get("type") == "tool_result"]

    def passes_broken_arguments(self, request: Request) -> bool:
        names = self.tools(request)
        return self.wants_stream(request) and any(self._eager(request, name) for name in names)

    def _envelope(self, request: Request) -> dict[str, Any]:
        # In a message thread, a request holds only what is new, and the API remembers the rest.
        # This server has no memory: it writes the tools into the id, which comes back next time.
        # https://platform.claude.com/docs/en/build-with-claude/message-threads
        tools = sorted(self.tools(request)) if field_of(request, "thread") else []
        return {
            "id": ".".join([f"msg_{key_of(request)}", *tools]),
            "type": "message",
            "role": "assistant",
            "model": field_of(request, "model", "claude-opus-5-6"),
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
        }

    def _eager(self, request: Request, name: str) -> bool:
        """Does the program want tool inputs as they are written, or only whole parameters?"""
        if "fine-grained-tool-streaming" in request.headers.get("anthropic-beta", ""):
            return True
        tools = field_of(request, "tools") or []
        return any(t.get("name") == name and t.get("eager_input_streaming") for t in tools)


def whole_pairs(arguments: str, close: bool = True) -> str:
    """Drop a parameter that is cut in the middle.

    The API "buffers each key and value in `input` until it is complete", so when an answer ends at
    the token limit, the parameters before the last comma are there and the unfinished one is not.
    https://platform.claude.com/docs/en/build-with-claude/streaming#input-json-delta
    """
    try:
        json.loads(arguments)
    except ValueError:
        depth = last_comma = 0
        in_string = escaped = False
        for position, char in enumerate(arguments):
            if in_string:
                in_string = escaped or char != '"'
                escaped = char == "\\" and not escaped
            elif char == '"':
                in_string = True
            elif char in "{[":
                depth += 1
            elif char in "}]":
                depth -= 1
            elif char == "," and depth == 1:
                last_comma = position
        kept = arguments[:last_comma]
        return (kept or "{") + "}" if close else kept
    return arguments


def _usage(answer: Answer) -> dict[str, Any]:
    written = len(pieces(answer.text or "")) + sum(len(pieces(c.arguments)) for c in answer.calls)
    return {
        "input_tokens": 20,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
        "output_tokens": written,
    }
