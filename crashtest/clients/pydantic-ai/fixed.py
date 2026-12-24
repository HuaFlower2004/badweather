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


def run(agent, prompt):
    result = agent.run_sync(prompt)
    print(result.output)
    print("finish_reason:", result.response.finish_reason, file=sys.stderr)


async def run_stream(agent, prompt):
    async with agent.run_stream(prompt) as result:
        async for text in result.stream_text(delta=True):
            print(text, end="", flush=True)
    print()
    reason = result.response.finish_reason
    if reason in (None, "length", "content_filter", "error"):
        raise RuntimeError(f"the answer is not complete (finish_reason: {reason})")
    print("finish_reason:", reason, file=sys.stderr)


match sys.argv[1]:
    case "plain":
        run(Agent(MODEL), QUESTION)
    case "stream":
        asyncio.run(run_stream(Agent(MODEL), QUESTION))
    case "agent":
        run(Agent(MODEL, tools=[delete_folder]), TASK)
    case "agent-stream":
        asyncio.run(run_stream(Agent(MODEL, tools=[delete_folder]), TASK))
