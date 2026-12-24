"""After "Running Agents" on https://docs.agno.com"""

import itertools
import logging
import sys

from agno.agent import Agent, RunEvent
from agno.exceptions import StopAgentRun
from agno.models.openai import OpenAIResponses
from agno.run import RunStatus

QUESTION = "Can I delete the backup from 2019?"
TASK = "Delete the backup from 2019."

calls = itertools.count(1)


# Agno logs to stdout if that is no terminal. Here it goes to stderr, to keep the answer apart.
for handler in logging.getLogger("agno").handlers:
    handler.setStream(sys.stderr)


def delete_folder(path: str) -> str:
    """Delete a folder and everything in it."""
    # After `tool_call_limit` calls Agno refuses to run a tool, and goes on asking the model.
    if next(calls) > 5:
        raise StopAgentRun("The model calls the same tool again and again.")
    print("deleted", path, flush=True)
    return f"deleted {path}"


def agent(*tools):
    return Agent(model=OpenAIResponses(id="gpt-5.4"), tools=list(tools))


def run(agent, prompt):
    response = agent.run(prompt)
    if response.status is RunStatus.error:
        raise RuntimeError(response.content)
    if not response.content:
        raise RuntimeError("no answer after at most 5 steps")
    print(response.content)
    print("status:", response.status.value, file=sys.stderr)


def run_stream(agent, prompt):
    for chunk in agent.run(prompt, stream=True, stream_events=True):
        if chunk.event == RunEvent.run_content and chunk.content:
            print(chunk.content, end="", flush=True)
        elif chunk.event == RunEvent.run_error:
            raise RuntimeError(chunk.content)
        elif chunk.event == RunEvent.model_request_completed and not chunk.output_tokens:
            # The token counts come with the last event of a stream.
            raise RuntimeError("the answer is not complete")
    print()


match sys.argv[1]:
    case "plain":
        run(agent(), QUESTION)
    case "stream":
        run_stream(agent(), QUESTION)
    case "agent":
        run(agent(delete_folder), TASK)
    case "agent-stream":
        run_stream(agent(delete_folder), TASK)
