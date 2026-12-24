# badweather

**A local LLM API that fails on purpose. Run your agent against it, and see what it does when a stream breaks off.**

English | [简体中文](README.zh-CN.md) | [The whole table](https://huaflower2004.github.io/badweather/)

[![CI](https://github.com/HuaFlower2004/badweather/actions/workflows/ci.yml/badge.svg)](https://github.com/HuaFlower2004/badweather/actions/workflows/ci.yml)
[![Python 3.10 or later](https://img.shields.io/badge/python-3.10%20or%20later-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

<a href="https://huaflower2004.github.io/badweather/"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/table-dark.svg">
  <img src="docs/assets/table-light.svg" alt="A table of 18 programs and 10 failures. In the column for a stream that just ends, 9 cells are red.">
</picture></a>

This is what 17 LLM libraries do with their default settings when the API under them fails, in 10 of the 33 situations
that were measured. Green is a right result or a clear error. Red means that nobody notices.
[The whole table](https://huaflower2004.github.io/badweather/) shows for each cell which bytes were sent, what the
program printed, which line in the library decides, and what helps.

- **Half an answer often passes for a whole one.** The model was about to say "Yes, you can delete it. But copy Zoë's
  photos first." The stream ends after the first sentence, without an error, and without the mark that closes every
  complete stream. In 9 of 18 programs "Yes, you can delete it." comes out as the answer. The SDKs of
  [OpenAI](https://huaflower2004.github.io/badweather/#openai-python/cut-stream) and
  [Anthropic](https://huaflower2004.github.io/badweather/#anthropic-python/cut-stream) are among them.
- **Half a tool call can run.** The token limit is reached inside `{"path": "/backups/2019"}`.
  [LangChain](https://huaflower2004.github.io/badweather/#langchain/length-tool-stream) closes the open quotes, and its
  agent runs `delete_folder` on `/backups`. [LlamaIndex](https://huaflower2004.github.io/badweather/#llama-index/length-tool-stream)
  runs it on `None`.
- **The address of the API matters.** LangChain raises an error if
  [a stream from api.openai.com is cut](https://huaflower2004.github.io/badweather/#langchain/cut-tool-call). If the
  same stream comes from a gateway, it does not, and the folder is `/backups` again.
- **Five of 14 agents have no brakes.** When the model calls the same tool forever, they are still at it after a minute.
  [Anthropic's tool runner](https://huaflower2004.github.io/badweather/#anthropic-node/tool-loop) sent more than 4,000
  requests in that time.
- **A tool can run twice.** After three errors in a row,
  [CrewAI](https://huaflower2004.github.io/badweather/#crewai/outage-after-tool) starts the whole task over, including
  the tool that has already done its work.

All 17 read the streams right that are unusual but legal: comment lines, CR LF, a character cut in two, an event that
nobody knows.

## Quick start

```sh
uvx badweather run -- python my_agent.py
```

badweather is not on PyPI yet. Until it is, write `uvx --from git+https://github.com/HuaFlower2004/badweather badweather`
instead of `uvx badweather`, or install it with `pip install git+https://github.com/HuaFlower2004/badweather`. It needs
Python 3.10 or newer and has no dependencies.

badweather runs your program in good weather first, and then once for each failure at each answer. There is no model, no
key and no network involved. The program needs no change if it takes the address of the API from `OPENAI_BASE_URL` or
`ANTHROPIC_BASE_URL`, as the official SDKs do and all the libraries in the table.

Here it runs [an agent of 60 lines](examples/agent.py) that uses nothing but the `openai` package:

![The report on examples/agent.py: rate-limit and outage are fine, stall is still waiting, and cut-stream, length and tool-loop went wrong without a word.](docs/assets/report.svg)

`--action` names the lines of the output that stand for something done. With it, a tool that runs with a wrong argument
is told from any other wrong output. The exit code is 1 if something went wrong without a word, so this works as a check
in CI.

## With your own tools

The built-in conversation has one question, one task and one tool, `delete_folder`. For your own prompts and tools,
record a real run once:

```sh
uvx badweather record -- python my_agent.py   # with your key, against the real API
uvx badweather run -- python my_agent.py      # the same conversation, broken in every way
```

The recording is a JSON file in `.badweather/`. Your keys are never written to it. Your prompts and the answers are, so
look at it before you commit it.

## In your tests, and by hand

The package brings a pytest fixture:

```python
def test_half_an_answer_is_an_error(bad_weather):
    bad_weather("cut-stream")
    with pytest.raises(IncompleteAnswer):
        ask("Can I delete the backup from 2019?")
```

And `serve` is the API alone, for a program in any language:

```console
$ badweather serve cut-stream --port 8080
cut-stream: Half of the answer, then a correct end of the HTTP body (the last chunk). What is missing is `[DONE]`, `response.completed` or `message_stop`.

export OPENAI_BASE_URL=http://127.0.0.1:8080/v1
export OPENAI_API_BASE=http://127.0.0.1:8080/v1
export ANTHROPIC_BASE_URL=http://127.0.0.1:8080

Any key will do. Ctrl-C stops the server.
```

## What can fail

| When | Failures |
|---|---|
| Instead of an answer | `rate-limit` `rate-limit-long` `overloaded` `outage` `down` `bad-key` `too-long` `reset` `silence` `html-page` |
| In the middle of a stream | `error-in-stream` `cut-stream` `reset-stream` `stall` `only-pings` |
| In the answer | `length` `filtered` `empty` `new-finish-reason` |
| Around a tool call | `bad-json` `unknown-tool` `missing-argument` `tool-loop` |
| Unusual, but legal | `crlf` `comments` `split-character` `line-separator` `extra-event` `no-usage` |

They work for OpenAI chat completions, OpenAI responses and Anthropic messages, and are left out where they cannot
happen: responses, for example, have no finish reason. `badweather list cut-stream` says which bytes are sent, where
this was seen in real life, and what a good client does.

## How it works

A failure is a function that takes the good answer and yields what goes over the wire instead:

```python
def cut_stream(turn: Turn) -> Steps:
    """Half of the answer, then a correct end of the HTTP body (the last chunk). What is missing is
    `[DONE]`, `response.completed` or `message_stop`."""
    yield from turn.first_half()
    yield Send(LAST_CHUNK)
```

The server writes these steps to a plain socket. A web framework would decide on its own how bytes become packets and
how a connection ends, and here these two are the point: `cut-stream` ends the body in good order, `reset-stream` ends
the connection with a RST. Nothing is left to chance. Even the ids are made from the request, so that a run can be
repeated byte for byte.

The verdict looks only at what anybody can see from outside: the exit code, the output, and whether the program still
runs. An error is clear if it names the problem. A wrong result is red if there is no error, no warning and no new line
in the log. The rules are in [`verdict.py`](src/badweather/verdict.py). They are the same for your program and for the
libraries in the table.

## How the table was measured

Each cell is one run of a small program that follows the quick start of the library. The programs, their outputs and
the reasons are in [`crashtest/`](crashtest/README.md), and one command repeats a cell:

```sh
git clone https://github.com/HuaFlower2004/badweather && cd badweather
uv run python -m crashtest langchain length-tool-stream --bytes
```

- The programs call the official addresses. A proxy in their environment leads to the local server. Under a local
  address some libraries check less, and the table would blame them for it.
- Each red cell comes with a link to the line that decides, and with a few lines of code that help. All 25 red cells
  were measured again with these lines, and none is red then.
- This is not a ranking. Many red cells follow from a documented decision: OpenAI's guide, for example, leaves it to
  you to look for the last event. If a cell is unfair to a library, please
  [open an issue](https://github.com/HuaFlower2004/badweather/issues).

A CI job repeats all of it once a week with the newest versions, and updates the page.

## Other tools

- [ChaosLLM](https://github.com/elijaharasavilli/chaosllm) gives your app a grade and tips. It also breaks MCP servers,
  web tools and document search, knows Gemini, and has
  [its own table of seven agent frameworks](https://github.com/elijaharasavilli/chaosllm/blob/main/case-studies/frameworks.md).
- [AIMock](https://github.com/CopilotKit/aimock) imitates many more APIs, from images to vector databases, for whole
  test suites, and can break a share of the answers.
- [llmposter](https://github.com/SkillDoAI/llmposter) serves fixtures from one Rust binary, with seeded chaos.
- [AgentBreak](https://github.com/mnvsk97/agentbreak) tests a whole agent, with poisoned tools and prompt injection.
- [errorworks](https://github.com/dta-au/errorworks) sets error rates for load on pipelines, also for web pages, object
  storage and mail.

badweather does less than these. It puts one failure at one exact place, down to the packet, and says what came out. Take
one of the others if you want random faults, load, security tests or fake tools.

## Limits

- It judges what a program prints. For a web app, write a small script that sends one request to it and prints the reply.
- `run`, `serve` and the fixture move the API to 127.0.0.1. A library that is stricter with the official address is less
  strict there. For LangChain, `require_finish_signal=True` turns the same check on for every address.
- There is no Gemini API, no WebSocket and no HTTP/2. Requests for something else than an answer of the model, such as
  embeddings, are answered from the recording, or with a 404.
- The table has one run per cell, on Windows 11. Whether the text of an error names the problem is decided by a list of
  words, which you can read in [`failures.py`](src/badweather/failures.py).

## Contributing

A failure from real life that is missing, a cell that is wrong, a library that should be in the table: see
[CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
