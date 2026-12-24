"""After the README of https://github.com/openai/openai-agents-python and "Streaming" in its docs"""

import asyncio
import sys

from agents import Agent, Runner, function_tool
from openai.types.responses import ResponseTextDeltaEvent

QUESTION = "Can I delete the backup from 2019?"
TASK = "Delete the backup from 2019."


@function_tool
def delete_folder(path: str) -> str:
    """Delete a folder and everything in it."""
    print("deleted", path, flush=True)
    return f"deleted {path}"


def agent(*tools):
    return Agent(name="Assistant", instructions="You are a helpful assistant", tools=list(tools))


def run(agent, prompt):
    result = Runner.run_sync(agent, prompt)
    print(result.final_output)


async def run_stream(agent, prompt):
    result = Runner.run_streamed(agent, input=prompt)
    async for event in result.stream_events():
        if event.type == "raw_response_event" and isinstance(event.data, ResponseTextDeltaEvent):
            print(event.data.delta, end="", flush=True)
    print()


match sys.argv[1]:
    case "plain":
        run(agent(), QUESTION)
    case "stream":
        asyncio.run(run_stream(agent(), QUESTION))
    case "agent":
        run(agent(delete_folder), TASK)
    case "agent-stream":
        asyncio.run(run_stream(agent(delete_folder), TASK))
