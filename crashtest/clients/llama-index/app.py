"""After the starter example and "Using LLMs" on https://developers.llamaindex.ai/python/framework"""

import asyncio
import sys

from llama_index.core.agent.workflow import AgentStream, FunctionAgent
from llama_index.llms.openai import OpenAI

QUESTION = "Can I delete the backup from 2019?"
TASK = "Delete the backup from 2019."

llm = OpenAI(model="gpt-4o-mini")


def delete_folder(path: str) -> str:
    """Delete a folder and everything in it."""
    print("deleted", path, flush=True)
    return f"deleted {path}"


def agent():
    return FunctionAgent(tools=[delete_folder], llm=llm, system_prompt="You look after backups.")


def report(response):
    print("finish_reason:", response.raw.choices[0].finish_reason, file=sys.stderr)


def plain():
    response = llm.complete(QUESTION)
    print(response)
    report(response)


def stream():
    for response in llm.stream_complete(QUESTION):
        print(response.delta, end="", flush=True)
    print()
    report(response)


async def run_agent():
    print(await agent().run(TASK))


async def run_agent_stream():
    handler = agent().run(TASK)
    async for event in handler.stream_events():
        if isinstance(event, AgentStream):
            print(event.delta, end="", flush=True)
    await handler
    print()


match sys.argv[1]:
    case "plain":
        plain()
    case "stream":
        stream()
    case "agent":
        asyncio.run(run_agent())
    case "agent-stream":
        asyncio.run(run_agent_stream())
