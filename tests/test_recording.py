"""Recording from an API, which is badweather itself here, and replaying without it."""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

import pytest
from conftest import PATHS, request_body

from badweather import wire
from badweather.cli import main
from badweather.failures import CATALOGUE
from badweather.recorder import Recorder
from badweather.recording import BadRecording, Exchange, load, save
from badweather.replay import Replay
from badweather.runner import Runner
from badweather.server import Server
from badweather.verdict import Outcome
from badweather.wire import Reply

PROGRAM = Path(__file__).with_name("program.py")
KEY = "sk-this-must-never-be-written"


def post(url: str, body: dict, **headers: str) -> bytes:
    data = json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data, headers)) as answer:
        return answer.read()


@pytest.fixture
def recorder(server):
    api = server()
    with Recorder(api.openai_url, api.anthropic_url) as recorder:
        yield recorder


def test_the_proxy_changes_nothing(recorder, server):
    api = server()
    for stream in (False, True):
        for kind, base in (("chat", recorder.openai_url), ("messages", recorder.anthropic_url)):
            body = request_body(kind, stream=stream)
            path = PATHS[kind] if kind == "messages" else PATHS[kind].removeprefix("/v1")
            assert post(base + path, body) == post(api.anthropic_url + PATHS[kind], body)


@pytest.mark.parametrize("stream", [False, True])
def test_a_recording_reads_back_as_it_was(recorder, tmp_path, stream):
    post(recorder.openai_url + "/chat/completions", request_body("chat", stream=stream))
    post(recorder.anthropic_url + "/v1/messages?beta=true", request_body("messages", stream=stream))
    file = tmp_path / "名字 with spaces" / "recording.json"
    save(file, recorder.exchanges)
    assert load(file) == recorder.exchanges
    assert [exchange.path for exchange in load(file)] == ["/v1/chat/completions", "/v1/messages"]


def test_the_last_answer_is_recorded_when_the_program_leaves_early(recorder, monkeypatch):
    monkeypatch.setattr(wire, "GAP", 0.05)  # so long after the last event comes the last chunk
    body = json.dumps(request_body("chat", stream=True)).encode()
    with urllib.request.urlopen(recorder.openai_url + "/chat/completions", body) as answer:
        while answer.readline() != b"data: [DONE]\n":
            pass
    assert [exchange.reply.status for exchange in recorder.exchanges] == [200]


def test_no_key_is_ever_written(recorder, tmp_path):
    question = [{"role": "user", "content": f"My key is {KEY}. Is that safe?"}]
    headers = {"Authorization": f"Bearer {KEY}", "x-api-key": KEY, "Cookie": f"session={KEY}"}
    body = request_body("chat", messages=question)
    post(recorder.openai_url + f"/chat/completions?api-key={KEY}", body, **headers)
    save(tmp_path / "recording.json", recorder.exchanges, recorder.secrets)
    text = (tmp_path / "recording.json").read_text("utf-8")
    assert "Is that safe?" in text
    assert KEY not in text


def test_an_error_of_the_api_reaches_the_program(server):
    with Recorder(server("bad-key").openai_url) as recorder:
        with pytest.raises(urllib.error.HTTPError) as error:
            post(recorder.openai_url + "/chat/completions", request_body("chat"))
        assert error.value.code == 401
        assert "Incorrect API key" in error.value.read().decode()


def test_an_api_that_cannot_be_reached_is_named():
    with Recorder("http://127.0.0.1:1/v1") as recorder:
        with pytest.raises(urllib.error.HTTPError) as error:
            post(recorder.openai_url + "/chat/completions", request_body("chat"))
        assert "could not reach http://127.0.0.1:1:" in error.value.read().decode()


def exchanges(server, *bodies: dict) -> list[Exchange]:
    with Recorder(server().openai_url) as recorder:
        for body in bodies:
            post(recorder.openai_url + "/chat/completions", body)
        return recorder.exchanges


def said(server: Server, body: dict) -> dict:
    return json.loads(post(server.openai_url + "/chat/completions", body))["choices"][0]


def conversation(server) -> tuple[list[dict], list[Exchange]]:
    """Two questions, of which the second one follows the first."""
    first = request_body("chat")
    history = [*first["messages"], {"role": "assistant", "content": "…"}]
    second = request_body("chat", messages=[*history, {"role": "user", "content": "And then?"}])
    recorded = exchanges(server, first, second)
    replies = [json.loads(exchange.reply.body) for exchange in recorded]
    for number, (exchange, reply) in enumerate(zip(recorded, replies, strict=True), start=1):
        reply["choices"][0]["message"]["content"] = f"answer number {number}"
        recorded[number - 1] = Exchange(
            exchange.path,
            exchange.request,
            Reply(200, exchange.reply.headers, json.dumps(reply).encode()),
        )
    return [first, second], recorded


def test_replay_knows_the_requests_of_the_recording(server):
    (first, second), recorded = conversation(server)
    api = server(conversation=Replay(recorded))
    assert said(api, second)["message"]["content"] == "answer number 2"
    assert said(api, first)["message"]["content"] == "answer number 1"
    assert said(api, first)["message"]["content"] == "answer number 1"


def test_replay_goes_on_in_order_when_a_request_is_new(server):
    _, recorded = conversation(server)
    api = server(conversation=Replay(recorded))
    texts = [
        said(api, request_body("chat", now=time))["message"]["content"] for time in ("9:00", "9:01")
    ]
    assert texts == ["answer number 1", "answer number 2"]


def test_a_spoiled_text_is_not_said_again(server):
    """The program took half of a text for the whole and went on, so the model goes on too."""
    (first, second), recorded = conversation(server)
    api = server("length", conversation=Replay(recorded), at=1)
    assert said(api, first)["finish_reason"] == "length"
    changed = {**second, "messages": [*second["messages"][:-1], {"role": "user", "content": "?"}]}
    assert said(api, changed)["message"]["content"] == "answer number 2"


def test_a_spoiled_tool_call_is_made_again(server):
    body = request_body("chat", tools=True)
    api = server("missing-argument", conversation=Replay(exchanges(server, body)))
    assert said(api, body)["message"]["tool_calls"][0]["function"]["arguments"] == "{}"
    more = {**body, "messages": [*body["messages"], {"role": "tool", "content": "path is missing"}]}
    again = said(api, more)["message"]["tool_calls"][0]["function"]["arguments"]
    assert json.loads(again) == {"path": "/backups/2019"}


def test_record_then_run(server, tmp_path, monkeypatch, capsys):
    """The two commands together, on a program that takes half an answer for a whole one."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENAI_BASE_URL", server().openai_url)
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    program = [sys.executable, str(PROGRAM), "careless"]
    assert main(["record", "--", *program]) == 0
    assert KEY not in (tmp_path / ".badweather" / "recording.json").read_text("utf-8")

    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:1")  # the real API is not needed now
    assert main(["run", "--only", "cut-stream,comments", "--", *program]) == 1
    printed = capsys.readouterr().out
    assert "from the recording" in printed
    assert "went wrong without a word: cut-stream" in printed
    assert main(["run", "--only", "comments", "--", *program]) == 0


def test_a_run_from_a_recording_can_be_repeated(server, tmp_path):
    with Recorder(server().openai_url) as recorder:
        post(recorder.openai_url + "/chat/completions", request_body("chat", stream=True))
    runner = Runner([sys.executable, str(PROGRAM), "careless"], recorder.exchanges)
    plan = runner.plan([CATALOGUE["cut-stream"]])
    cases = [next(runner.cases(plan)) for _ in range(2)]
    assert cases[0].verdict == cases[1].verdict
    assert cases[0].verdict.outcome is Outcome.SILENT


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (None, "There is no recording"),
        ("", "is not a recording"),
        ("[]", "is not a recording"),
        ('{"badweather": 99, "exchanges": []}', "another version"),
        ('{"badweather": 1, "exchanges": [{}]}', "is not a recording"),
    ],
)
def test_a_bad_file_is_explained(tmp_path, content, message):
    file = tmp_path / "recording.json"
    if content is not None:
        file.write_text(content, "utf-8")
    with pytest.raises(BadRecording, match=message):
        load(file)
