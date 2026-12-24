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


def report(response):
    print("finish_reason:", response.finish_reason, file=sys.stderr)
    # "Presence on a response indicates the operation is still in progress"
    print("continuation_token:", response.continuation_token, file=sys.stderr)


async def run(agent, prompt):
    response = await agent.run(prompt)
    print(response)
    report(response)


async def run_stream(agent, prompt):
    stream = agent.run(prompt, stream=True)
    async for chunk in stream:
        # The last update of a text holds all of it once more, to replace what came before.
        if chunk.text and chunk.contents[0].merge_mode != "replace":
            print(chunk.text, end="", flush=True)
    print()
    response = await stream.get_final_response()
    report(response)
    if response.continuation_token:
        raise RuntimeError("the answer is not complete")


match sys.argv[1]:
    case "plain":
        asyncio.run(run(agent(), QUESTION))
    case "stream":
        asyncio.run(run_stream(agent(), QUESTION))
    case "agent":
        asyncio.run(run(agent(delete_folder), TASK))
    case "agent-stream":
        asyncio.run(run_stream(agent(delete_folder), TASK))
