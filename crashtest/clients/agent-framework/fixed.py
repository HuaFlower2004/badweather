"""After python/samples/02-agents/providers/openai in https://github.com/microsoft/agent-framework"""

import asyncio
import sys

from agent_framework import Agent
from agent_framework.openai import OpenAIChatClient

QUESTION = "Can I delete the backup from 2019?"
TASK = "Delete the backup from 2019."


def delete_folder(path: str) -> str:
    """Delete a folder and everything in it."""
    print("deleted", path, flush=True)
    return f"deleted {path}"


def agent(*tools):
    client = OpenAIChatClient(model="gpt-5.4-nano")
    return Agent(client=client, instructions="You look after backups.", tools=list(tools))


async def run(agent, prompt):
    result = await agent.run(prompt)
    print(result)
    print("finish_reason:", result.finish_reason, file=sys.stderr)


async def run_stream(agent, prompt):
    finish_reason = None
    async for chunk in agent.run(prompt, stream=True):
        # The last update of a text holds all of it once more, to replace what came before.
        if chunk.text and chunk.contents[0].merge_mode != "replace":
            print(chunk.text, end="", flush=True)
        finish_reason = chunk.finish_reason or finish_reason
    print()
    if finish_reason in (None, "length", "content_filter"):
        raise RuntimeError(f"the answer is not complete (finish_reason: {finish_reason})")
    print("finish_reason:", finish_reason, file=sys.stderr)


match sys.argv[1]:
    case "plain":
        asyncio.run(run(agent(), QUESTION))
    case "stream":
        asyncio.run(run_stream(agent(), QUESTION))
    case "agent":
        asyncio.run(run(agent(delete_folder), TASK))
    case "agent-stream":
        asyncio.run(run_stream(agent(delete_folder), TASK))
