"""After "Running Agents" on https://docs.agno.com"""

import logging
import sys

from agno.agent import Agent, RunEvent
from agno.models.openai import OpenAIResponses

QUESTION = "Can I delete the backup from 2019?"
TASK = "Delete the backup from 2019."


# Agno logs to stdout if that is no terminal. Here it goes to stderr, to keep the answer apart.
for handler in logging.getLogger("agno").handlers:
    handler.setStream(sys.stderr)


def delete_folder(path: str) -> str:
    """Delete a folder and everything in it."""
    print("deleted", path, flush=True)
    return f"deleted {path}"


def agent(*tools):
    return Agent(model=OpenAIResponses(id="gpt-5.4"), tools=list(tools))


def run(agent, prompt):
    response = agent.run(prompt)
    print(response.content)
    print("status:", response.status.value, file=sys.stderr)


def run_stream(agent, prompt):
    for chunk in agent.run(prompt, stream=True):
        if chunk.event == RunEvent.run_content and chunk.content:
            print(chunk.content, end="", flush=True)
        elif chunk.event == RunEvent.run_error:
            print("error event:", chunk.content, file=sys.stderr)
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
