"""What goes over the wire, seen from a plain socket."""

from __future__ import annotations

import json
import re
import urllib.request

import pytest
import sse
from conftest import PATHS, ask, request_body

from badweather import wire
from badweather.failures import CATALOGUE, Group
from badweather.verdict import Run

CALM = "Yes, you can delete it. But copy Zoë's photos first."
HALF = "Yes, you can delete it. "
APIS = list(PATHS)


def text_in(api: str, body: bytes) -> str:
    """The text of a streamed answer, put together the way each API describes it."""
    text = ""
    for kind, data in sse.read(body):
        if data == "[DONE]":
            continue
        event = json.loads(data)
        if api == "chat":
            for choice in event.get("choices", []):
                text += choice["delta"].get("content") or ""
        elif kind == "response.output_text.delta":
            text += event["delta"]
        elif kind == "content_block_delta":
            text += event["delta"]["text"]
    return text


def last_event(api: str, body: bytes) -> str:
    kind, data = sse.read(body)[-1]
    return data if api == "chat" else kind


ENDS = {"chat": "[DONE]", "responses": "response.completed", "messages": "message_stop"}


@pytest.fixture
def unhurried(monkeypatch):
    """Longer pauses between the packets, so that a busy machine reads them one by one too."""
    monkeypatch.setattr(wire, "GAP", 0.05)


@pytest.mark.parametrize("api", APIS)
def test_a_good_document(server, api):
    response = ask(server(), api)
    body = json.loads(response.body)
    text = {
        "chat": lambda: body["choices"][0]["message"]["content"],
        "responses": lambda: body["output"][0]["content"][0]["text"],
        "messages": lambda: body["content"][0]["text"],
    }[api]()
    assert (response.status, text) == (200, CALM)


@pytest.mark.usefixtures("unhurried")
@pytest.mark.parametrize("api", APIS)
def test_a_good_stream(server, api):
    response = ask(server(), api, request_body(api, stream=True))
    assert "content-type: text/event-stream" in response.head
    assert text_in(api, response.body) == CALM
    assert last_event(api, response.body) == ENDS[api]
    assert response.end == "last chunk"
    assert len(response.packets) > 10, "each event is a packet of its own"


def test_event_names_match_their_data(server):
    for api in ("responses", "messages"):
        body = ask(server(), api, request_body(api, stream=True)).body
        assert all(json.loads(data)["type"] == kind for kind, data in sse.read(body))


def test_the_events_of_a_responses_stream_are_numbered(server):
    body = ask(server(), "responses", request_body("responses", stream=True)).body
    numbers = [json.loads(data)["sequence_number"] for _, data in sse.read(body)]
    assert numbers == list(range(len(numbers)))


def test_usage_in_a_chat_stream_only_when_asked_for(server):
    plain = ask(server(), "chat", request_body("chat", stream=True)).body
    asked = request_body("chat", stream=True, stream_options={"include_usage": True})
    with_usage = ask(server(), "chat", asked).body
    assert b'"usage"' not in plain
    *_, last, done = sse.read(with_usage)
    assert (json.loads(last[1])["choices"], done[1]) == ([], "[DONE]")
    assert json.loads(last[1])["usage"]["total_tokens"] > 0


@pytest.mark.parametrize("api", APIS)
def test_cut_stream_ends_correctly_for_http_and_without_the_last_event(server, api):
    response = ask(server("cut-stream"), api, request_body(api, stream=True))
    assert text_in(api, response.body) == HALF
    assert last_event(api, response.body) != ENDS[api]
    assert response.end == "last chunk"


@pytest.mark.parametrize("api", APIS)
def test_reset_stream_ends_with_a_rst(server, api):
    response = ask(server("reset-stream"), api, request_body(api, stream=True))
    assert response.end == "RST"
    assert text_in(api, response.body) == HALF


@pytest.mark.parametrize("api", APIS)
def test_reset_breaks_before_the_first_byte_and_passes(server, api):
    weather = server("reset")
    first, second = ask(weather, api), ask(weather, api)
    assert (first.head, first.end) == ("", "RST")
    assert second.status == 200


@pytest.mark.parametrize("api", APIS)
def test_stall_keeps_the_connection_open(server, api):
    response = ask(server("stall"), api, request_body(api, stream=True), timeout=0.7)
    assert (text_in(api, response.body), response.end) == (HALF, "timeout")


def test_only_pings_sends_what_the_api_calls_a_sign_of_life(server):
    chat = ask(server("only-pings"), "chat", request_body("chat", stream=True), timeout=1.5)
    messages = ask(
        server("only-pings"), "messages", request_body("messages", stream=True), timeout=1.5
    )
    assert chat.packets[-1].endswith(b": keep-alive\n\n\r\n")
    assert sse.read(messages.body)[-1] == ("ping", '{"type":"ping"}')


@pytest.mark.parametrize(
    ("api", "expected"),
    [
        ("chat", {"error": {"type": "server_error"}}),
        ("responses", {"type": "error", "code": "server_error"}),
        ("messages", {"type": "error", "error": {"type": "overloaded_error"}}),
    ],
)
def test_the_error_event_has_the_shape_of_the_api(server, api, expected):
    body = ask(server("error-in-stream"), api, request_body(api, stream=True)).body
    last = json.loads(sse.read(body)[-1][1])
    for name, value in expected.items():
        assert last[name] == value or value.items() <= last[name].items()


@pytest.mark.parametrize("failure", ["crlf", "comments", "split-character", "extra-event"])
@pytest.mark.parametrize("api", APIS)
def test_unusual_but_legal_streams_say_the_same(server, api, failure):
    calm = ask(server(), api, request_body(api, stream=True)).body
    odd = ask(server(failure), api, request_body(api, stream=True)).body
    assert odd != calm or failure == "split-character"
    assert text_in(api, odd) == CALM
    known = sse.read(calm)
    assert [event for event in sse.read(odd) if event in known] == known


@pytest.mark.usefixtures("unhurried")
def test_a_character_is_really_cut_in_two(server):
    response = ask(server("split-character"), "chat", request_body("chat", stream=True))
    first, second = "ë".encode()
    ends = [packet.removesuffix(b"\r\n")[-1] for packet in response.packets]
    cut = ends.index(first)
    assert response.packets[cut + 1].partition(b"\r\n")[2][0] == second


def test_a_line_separator_is_sent_without_an_escape(server):
    body = ask(server("line-separator"), "chat", request_body("chat", stream=True)).body
    assert "\u2028".encode() in body
    assert text_in("chat", body).replace("\u2028", "") == CALM


@pytest.mark.parametrize("api", ["chat", "responses"])
@pytest.mark.parametrize("stream", [False, True])
def test_no_usage_removes_nothing_else(server, api, stream):
    asked = request_body(api, stream=stream)
    calm, without = ask(server(), api, asked).body, ask(server("no-usage"), api, asked).body
    assert b'"usage"' not in without
    if stream:
        assert text_in(api, without) == CALM
    else:
        expected = json.loads(calm)
        del expected["usage"]
        assert json.loads(without) == expected


def test_empty(server):
    assert json.loads(ask(server("empty"), "chat").body)["choices"] == []
    assert json.loads(ask(server("empty"), "responses").body)["output"] == []
    assert json.loads(ask(server("empty"), "messages").body)["content"] == []


@pytest.mark.parametrize(
    ("failure", "status"),
    [("rate-limit", 429), ("outage", 500), ("bad-key", 401), ("too-long", 400)],
)
@pytest.mark.parametrize("api", APIS)
def test_errors_have_a_message_where_the_api_puts_it(server, api, failure, status):
    response = ask(server(failure), api)
    assert response.status == status
    assert json.loads(response.body)["error"]["message"]


def test_overloaded_is_503_at_openai_and_529_at_anthropic(server):
    assert ask(server("overloaded"), "chat").status == 503
    assert ask(server("overloaded"), "messages").status == 529


@pytest.mark.parametrize("path", ["/v1/responses/input_tokens", "/v1/messages/count_tokens"])
def test_a_token_count_is_answered_even_if_the_model_is_down(server, path):
    weather = server("down")
    with urllib.request.urlopen(f"{weather.anthropic_url}{path}", data=b"{}") as response:
        assert json.load(response)["input_tokens"] == 20
    ask(weather, "responses")
    run = Run(0, "", "", 0, weather.visits)
    assert (run.requests, run.attempts) == (2, 1), "only a question is an attempt"


def test_every_failure_is_explained():
    for failure in CATALOGUE.values():
        assert failure.sends, failure.id
        assert failure.good, failure.id
        assert failure.sources, failure.id
        assert all(source.url.startswith("https://") for source in failure.sources)
        if failure.group is not Group.LEGAL and failure.id != "new-finish-reason":
            assert failure.names, f"{failure.id} needs a rule for clear errors"


@pytest.mark.parametrize("api", APIS)
def test_a_second_call_of_the_same_tool_has_a_new_id(server, api):
    """Agents put a conversation together by its ids, so a repeated one would replace the first."""

    def ids(body: dict) -> set[str]:
        document = json.loads(ask(weather, api, body).body)
        found = re.findall(r'"(?:id|call_id)": ?"([^"]+)"', json.dumps(document))
        return set(found)

    weather = server("tool-loop")
    first = request_body(api, tools=True)
    second = request_body(api, tools=True, metadata={"the tool": "says something"})
    assert ids(first) == ids(first)
    assert not ids(first) & ids(second)


@pytest.mark.parametrize("api", APIS)
def test_a_loop_ends_when_the_program_forbids_tool_calls(server, api):
    """Agents ask for a last answer like this, and a real model cannot call a tool then."""
    weather = server("tool-loop")
    no_tools = {"type": "none"} if api == "messages" else "none"
    ask(weather, api, request_body(api, tools=True))
    again = ask(weather, api, request_body(api, tools=True, more="results"))
    assert b"delete_folder" in again.body
    for last in (request_body(api, tools=True, tool_choice=no_tools), request_body(api)):
        body = ask(weather, api, last).body
        assert b"The task failed" in body
        assert b"backups/2019" not in body


def test_an_anthropic_message_thread_keeps_its_tools(server):
    """In a thread, later requests hold only what is new. The tools are not sent again."""
    api = server()
    first = request_body("messages", tools=True, thread={"type": "create"})
    call = json.loads(ask(api, "messages", first).body)
    assert call["content"][0]["name"] == "delete_folder"
    result = {"type": "tool_result", "tool_use_id": "call_1", "content": "deleted /backups/2019"}
    more = {
        "model": "m",
        "messages": [{"role": "user", "content": [result]}],
        "thread": {"type": "continue", "previous_message_id": call["id"]},
    }
    report = json.loads(ask(api, "messages", more).body)
    assert report["content"][0]["text"] == "Done. The backup from 2019 is gone."
