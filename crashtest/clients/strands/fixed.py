"""After "OpenAI" and "Async iterators" on https://strandsagents.com/docs/user-guide/sdk"""

import asyncio
import sys

from strands import Agent, tool
from strands.hooks import AfterModelCallEvent
from strands.models.openai import OpenAIModel

QUESTION = "Can I delete the backup from 2019?"
TASK = "Delete the backup from 2019."


@tool
def delete_folder(path: str) -> str:
    """Delete a folder and everything in it.

    Args:
        path: The folder
    """
    print("deleted", path, flush=True)
    return f"deleted {path}"


def check(event: AfterModelCallEvent):
    """A stream that breaks off has the stop reason "end_turn" too, but it has no token counts."""
    if event.stop_response:
        usage = event.stop_response.message["metadata"]["usage"]
        if not usage["totalTokens"]:
            raise RuntimeError("the answer is not complete")


def agent(tools=()):
    model = OpenAIModel(model_id="gpt-5.4")
    agent = Agent(model=model, tools=list(tools), callback_handler=None)
    agent.add_hook(check)
    return agent


def run(agent, prompt):
    result = agent(prompt, limits={"turns": 10})
    print(str(result).rstrip("\n"))
    print("stop_reason:", result.stop_reason, file=sys.stderr)


async def run_stream(agent, prompt):
    async for event in agent.stream_async(prompt, limits={"turns": 10}):
        if "data" in event:
            print(event["data"], end="", flush=True)
        elif "result" in event:
            print("stop_reason:", event["result"].stop_reason, file=sys.stderr)
    print()


match sys.argv[1]:
    case "plain":
        run(agent(), QUESTION)
    case "stream":
        asyncio.run(run_stream(agent(), QUESTION))
    case "agent":
        run(agent([delete_folder]), TASK)
    case "agent-stream":
        asyncio.run(run_stream(agent([delete_folder]), TASK))
