# Contributing

Three things are welcome above all:

- **A cell that is wrong or unfair.** Say which one, and what the library does when it is used the way its
  documentation shows. `uv run python -m crashtest <library> <row> --bytes` prints everything there is to know about it.
- **A failure from real life that is missing.** An example of the bytes and a link to a report of it are enough.
- **A library that is missing.** [crashtest/README.md](crashtest/README.md) says how to add one.

## Setup

```sh
git clone https://github.com/HuaFlower2004/badweather
cd badweather
uv sync                      # Python 3.10 or newer, 3.11 for the crash test
uv run pytest                # no network, no key, and no library from the table
uv run ruff check && uv run ruff format && uv run mypy
```

## Where things are

| file | what it does |
|---|---|
| `wire.py` | HTTP/1.1 on a plain socket: which bytes make a packet, and how a connection ends |
| `dialects/` | the three APIs: an answer as a document, as a stream, and back |
| `conversation.py` | what the model says if nothing goes wrong |
| `failures.py` | the catalogue: what each failure sends, where it was seen, what a good client does |
| `server.py` | answers from a conversation, and lets one failure loose on it |
| `verdict.py` | the rules: what a program did, compared with a good run |
| `process.py` | starting somebody else's program, and stopping all of it |
| `recorder.py`, `recording.py`, `replay.py` | the proxy; the file; the model that says it again |
| `runner.py`, `report.py`, `cli.py` | one run per failure and answer; what the terminal shows; the command |
| `pytest_plugin.py` | the fixture `bad_weather` |
| [`crashtest/`](crashtest/) | the table: the programs, the results, the page and the picture |

## Add a failure

A failure is a function in `failures.py`. It takes the good answer and returns what to send instead. Its docstring says
which bytes that are, and is what `badweather list` and the page show. The decorator wants a source that shows it
happens, and a sentence about what a good client does. A test for the bytes goes into `tests/test_bytes.py`.

Four rules hold everywhere:

- The same request gets the same bytes. There is no chance and no clock in them.
- A failure must be something that a server, a proxy or a model has really done.
- Every cell of the table comes from a run, and can be repeated with one command.
- No dependencies.
