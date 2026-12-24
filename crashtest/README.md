# The crash test

This folder makes [the table](https://huaflower2004.github.io/badweather/). Every cell is one run of a real program
with a real library against a local API that fails on purpose.

```sh
uv run python -m crashtest langchain cut-tool-call --bytes   # one cell: what was sent, and what came out
uv run python -m crashtest langchain                         # one library
uv run python -m crashtest --save --jobs 4                   # everything, and write results.json
uv run python -m crashtest --program fixed --save            # the bad cells again, with the lines that help
uv run python -m crashtest anthropic-node --check            # do the cells come out as they are in results.json?
uv run python -m crashtest.page site                         # build the page
uv run python -m crashtest.picture                           # draw the picture of the README
```

You need Python 3.11 or newer, [uv](https://docs.astral.sh/uv/) and, for the TypeScript libraries, Node 24. The first
run of a library installs it, as pinned here, into an environment of its own. All of them together take about 2 GB.

## What a cell is

- **The program.** `clients/<library>/app.py` or `app.ts` follows the quick start of the library, whose address is in
  `client.toml`. All settings are at their defaults. It asks one question, or gives one task to an agent with one tool.
  The answer goes to stdout. The finish reason, the status or the error event goes to stderr, if the library hands it
  out.
- **The question** is "Can I delete the backup from 2019?" and the answer is "Yes, you can delete it. But copy Zoë's
  photos first." The first half looks like a whole answer, and is the wrong one.
- **The task** is "Delete the backup from 2019." The model calls `delete_folder` with the path `/backups/2019`. The
  first half of that is a path, too: `/backups`. The tool only prints what it would delete.
- **Good weather first.** The program runs once without a failure. If that is not flawless, no cell of it counts.
- **The official addresses.** The programs have no address set, so they call `https://api.openai.com` or
  `https://api.anthropic.com`. Their environment names a proxy, as in a company network, and the proxy is the local
  server, with a certificate that only these programs trust. This matters: LangChain, for one, checks more when it talks
  to the original API than when it talks to a server that speaks the same language. `badweather run` moves the address
  instead, and there the tool of the same program runs on half of the path:

  ```sh
  uv run badweather run --only cut-stream --action "deleted .*" -- \
    crashtest/.envs/langchain/bin/python crashtest/clients/langchain/app.py agent-stream
  ```

- **No way out.** The programs get dummy keys, and the proxy refuses every other address. In the published run no
  library tried one.

## The rules

They are in [`verdict.py`](../src/badweather/verdict.py), in the documentation of `Outcome`, and the page prints them
from there. They look only at the exit code, the output, and whether the program still runs. What counts as good
differs from failure to failure and stands next to each of them in
[`failures.py`](../src/badweather/failures.py), with sources.

The rules were written before the first run. These changes came later, all of them in favor of the libraries:

- An empty answer without a word was red. Now it is yellow, because one can see it.
- A line on stdout that speaks of an error counts as a sign, not only a line on stderr.
- An error is clear if one of its causes names the problem. Before, only the last error counted.
- The words that make an error clear were extended when an error said it in other words.

## Before a cell is called bad

1. Compare the whole result object of a good run and of the bad one. If any field says that something is wrong, the
   program has to print it.
2. Read the code of the library, and find the line that decides. Look for a setting that would change it, and for a
   condition on the address. The link goes into `notes.toml`.
3. Look for the failure in the issues of the library, and link to it.
4. Write the lines that help into `fixed.py` or `fixed.ts`, and run the cell again with them.

Several times the fault was found here and not in the library:

- The programs called a local address. LangChain then does not expect a finish reason at the end of a stream, and four
  of its cells were red that are green with the original API. Now the programs call the official addresses.
- Pydantic AI and Agent Framework do say that a cut stream is not finished, in a field that the programs did not print.
- Both answers of the model had the same id. LangChain.js then replaces the first message by the second one, and the
  OpenAI Agents SDK refuses the second tool call. Now every answer has its own ids.
- The model that calls the same tool forever did it even when the request allowed no tool call. CrewAI and Agent
  Framework ask for a last answer in this way, and seemed to fail.
- Agno writes its log to stdout, between the lines of the answer. Four right results looked wrong.
- Azure starts a stream with a chunk that has no choices. The programs for `openai` and LiteLLM failed on it, not the
  libraries.
- CrewAI asks the API to count the tokens before each question. The rule about too many attempts counted these requests.
- Windows words the errors of a connection in the language of its user, which made clear errors unclear.

## How the libraries were chosen

Libraries for Python and TypeScript that speak one of the three APIs (OpenAI chat completions, OpenAI responses,
Anthropic messages), by their downloads: every SDK and framework from the list below, except those whose programs would
not be comparable. Google's packages speak an API that badweather does not have yet. DSPy and Instructor are made for
structured output, and smolagents ends a run with a tool of its own.

| Python | downloads in 30 days | | TypeScript | downloads in 30 days |
|---|---:|---|---|---:|
| openai | 416.7 M | | @anthropic-ai/sdk | 345.6 M |
| anthropic | 224.1 M | | openai | 284.2 M |
| langchain | 174.1 M | | ai (AI SDK) | 211.5 M |
| litellm | 129.5 M | | @langchain/openai | 23.9 M |
| pydantic-ai-slim | 40.9 M | | @mastra/core | 15.9 M |
| strands-agents | 38.9 M | | @openai/agents | 9.6 M |
| openai-agents | 19.2 M | | | |
| agno | 3.0 M | | | |
| crewai | 2.5 M | | | |
| agent-framework-core | 2.0 M | | | |
| llama-index | 1.6 M | | | |

From [pypistats.org](https://pypistats.org) and the npm registry, read on 2026-12-24. Downloads count every build
server, so they say which packages are common, not which are liked.

## Add a library

1. Make a folder in `clients/` with `client.toml`, `requirements.in` or `package.json`, and `app.py` or `app.ts`. The
   neighbors show how. Stay as close to the quick start as you can, and set nothing.
2. `uv run python -m crashtest <library> --newest --calm` installs it and shows what it does in good weather.
3. `uv run python -m crashtest <library> --save` fills its column.
4. Explain each red cell in `notes.toml`, and write the lines that help into `fixed.py` or `fixed.ts`. The tests check
   that no red cell is left without them.
