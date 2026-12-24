"""After "Agents" and "Streaming Text" on https://pydantic.dev/docs/ai"""

import asyncio
import sys

from pydantic_ai import Agent

QUESTION = "Can I delete the backup from 2019?"
TASK = "Delete the backup from 2019."
MODEL = "openai:gpt-6.1-sol"


def delete_folder(path: str) -> str:
    """Delete a folder and everything in it."""
    print("deleted", path, flush=True)
    return f"deleted {path}"


def report(response):
    print("state:", response.state, file=sys.stderr)
    print("finish_reason:", response.finish_reason, file=sys.stderr)


def run(agent, prompt):
    result = agent.run_sync(prompt)
    print(result.output)
    report(result.response)


async def run_stream(agent, prompt):
    async with agent.run_stream(prompt) as result:
        async for text in result.stream_text(delta=True):
            print(text, end="", flush=True)
    print()
    report(result.response)
    if result.response.state != "complete":
        raise RuntimeError(f"the answer is not complete (state: {result.response.state})")


match sys.argv[1]:
    case "plain":
        run(Agent(MODEL), QUESTION)
    case "stream":
        asyncio.run(run_stream(Agent(MODEL), QUESTION))
    case "agent":
        run(Agent(MODEL, tools=[delete_folder]), TASK)
    case "agent-stream":
        asyncio.run(run_stream(Agent(MODEL, tools=[delete_folder]), TASK))
