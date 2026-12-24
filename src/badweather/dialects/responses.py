"""OpenAI responses. https://developers.openai.com/api/reference/resources/responses"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from itertools import count
from typing import Any

from badweather.dialects.base import (
    CREATED,
    Answer,
    Dialect,
    ToolCall,
    field_of,
    key_of,
    payload_of,
    pieces,
    sse,
    text_of,
)
from badweather.dialects.chat import ERRORS, Chat
from badweather.wire import Reply, Request


class Responses(Dialect):
    name = "OpenAI responses"
    path = "/responses"
    # This API has a status instead of a finish reason. Here are the reasons for an incomplete one.
    stops = {"length": "max_output_tokens", "filter": "content_filter"}
    overloaded = 503
    extra_event = sse({"type": "response.weather", "sequence_number": 0}, "response.weather")
    has_finish_reason = False

    def document(self, answer: Answer, request: Request) -> dict[str, Any]:
        whole = answer.stop in ("end", "tools")
        key = key_of(request)
        items = [_message(answer.text, key, whole)] if answer.text is not None else []
        items += [_function_call(c, f"{key}_{i}", whole) for i, c in enumerate(answer.calls)]
        reason = None if whole else {"reason": self.stops.get(answer.stop, answer.stop)}
        return {
            **_envelope(request, "completed" if whole else "incomplete"),
            "completed_at": CREATED if whole else None,
            "incomplete_details": reason,
            "output": items,
            "usage": _usage(answer),
        }

    def events(self, answer: Answer, request: Request) -> Iterator[bytes]:
        numbers = count()

        def event(kind: str, **fields: Any) -> bytes:
            return sse({"type": kind, "sequence_number": next(numbers), **fields}, kind)

        started = _envelope(request, "in_progress")
        final = self.document(answer, request)
        yield event("response.created", response=started)
        yield event("response.in_progress", response=started)
        for index, item in enumerate(final["output"]):
            place = {"item_id": item["id"], "output_index": index}
            if item["type"] == "message":
                yield event(
                    "response.output_item.added",
                    output_index=index,
                    item={**item, "status": "in_progress", "content": []},
                )
                part = item["content"][0]
                place["content_index"] = 0
                yield event("response.content_part.added", **place, part={**part, "text": ""})
                for piece in pieces(part["text"]):
                    yield event("response.output_text.delta", **place, delta=piece, logprobs=[])
                yield event("response.output_text.done", **place, text=part["text"], logprobs=[])
                yield event("response.content_part.done", **place, part=part)
            else:
                yield event(
                    "response.output_item.added",
                    output_index=index,
                    item={**item, "status": "in_progress", "arguments": ""},
                )
                for piece in pieces(item["arguments"]):
                    yield event("response.function_call_arguments.delta", **place, delta=piece)
                yield event(
                    "response.function_call_arguments.done",
                    **place,
                    name=item["name"],
                    arguments=item["arguments"],
                )
            yield event("response.output_item.done", output_index=index, item=item)
        yield event(f"response.{final['status']}", response=final)

    def read(self, reply: Reply) -> Answer:
        if reply.events is None:
            final = Request("", "", {}, reply.body).json or {}
        else:
            endings = [payload_of(event).get("response") for event in reply.events]
            final = next((ending for ending in reversed(endings) if ending), {})
        text: list[str] = []
        calls: list[ToolCall] = []
        for item in final.get("output") or []:
            if item.get("type") == "message":
                text.append(text_of(item.get("content")))
            elif item.get("type") == "function_call":
                calls.append(ToolCall(item["name"], item["arguments"]))
        stop = "tools" if calls else "end"
        if final.get("status") == "incomplete":
            reason = (final.get("incomplete_details") or {}).get("reason")
            stop = "filter" if reason == "content_filter" else "length"
        return Answer("".join(text) or None, tuple(calls), stop)

    def error(self, status: int, headers: Mapping[str, str] | None = None) -> Reply:
        return Chat().error(status, headers)

    def error_event(self) -> bytes:
        _, code, message = ERRORS[500]
        error = {"type": "error", "sequence_number": 99, "code": code or "server_error"}
        return sse({**error, "message": message, "param": None}, "error")

    def is_delta(self, event: Mapping[str, Any]) -> bool:
        return str(event.get("type", "")).endswith(".delta")

    def tools(self, request: Request) -> frozenset[str]:
        if field_of(request, "tool_choice") == "none":
            return frozenset()
        return frozenset(tool.get("name", "") for tool in field_of(request, "tools") or [])

    def tool_results(self, request: Request) -> list[str]:
        items = field_of(request, "input")
        items = items if isinstance(items, list) else []
        return [text_of(i.get("output")) for i in items if i.get("type") == "function_call_output"]


def _message(text: str, key: str, whole: bool) -> dict[str, Any]:
    return {
        "type": "message",
        "id": f"msg_{key}",
        "status": "completed" if whole else "incomplete",
        "role": "assistant",
        "content": [{"type": "output_text", "text": text, "annotations": [], "logprobs": []}],
    }


def _function_call(call: ToolCall, key: str, whole: bool) -> dict[str, Any]:
    return {
        "type": "function_call",
        "id": f"fc_{key}",
        "call_id": f"call_{key}",
        "name": call.name,
        "arguments": call.arguments,
        "status": "completed" if whole else "incomplete",
    }


def _envelope(request: Request, status: str) -> dict[str, Any]:
    return {
        "id": f"resp_{key_of(request)}",
        "object": "response",
        "created_at": CREATED,
        "status": status,
        "completed_at": None,
        "error": None,
        "incomplete_details": None,
        "instructions": field_of(request, "instructions"),
        "max_output_tokens": field_of(request, "max_output_tokens"),
        "model": field_of(request, "model", "gpt-5"),
        "output": [],
        "parallel_tool_calls": True,
        "previous_response_id": None,
        "reasoning": {"effort": None, "summary": None},
        "store": True,
        "temperature": 1.0,
        "text": {"format": {"type": "text"}},
        "tool_choice": field_of(request, "tool_choice", "auto"),
        "tools": field_of(request, "tools") or [],
        "top_p": 1.0,
        "truncation": "disabled",
        "usage": None,
        "user": None,
        "metadata": {},
    }


def _usage(answer: Answer) -> dict[str, Any]:
    written = len(pieces(answer.text or "")) + sum(len(pieces(c.arguments)) for c in answer.calls)
    return {
        "input_tokens": 20,
        "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
        "output_tokens": written,
        "output_tokens_details": {"reasoning_tokens": 0},
        "total_tokens": 20 + written,
    }
