"""After "Quickstart" and "Streaming Crew Execution" on https://docs.crewai.com"""

import sys

from crewai import Agent, Crew, Task
from crewai.events import LLMCallCompletedEvent, crewai_event_bus
from crewai.tools import tool

QUESTION = "Can I delete the backup from 2019?"
TASK = "Delete the backup from 2019."

endings = []


@crewai_event_bus.on(LLMCallCompletedEvent)
def remember(source, event):
    endings.append(event.finish_reason)


def check():
    """The result does not say how the answer ended, but the event bus does."""
    crewai_event_bus.flush()
    if endings[-1] in (None, "length", "content_filter"):
        raise RuntimeError(f"the answer is not complete (finish_reason: {endings[-1]})")


@tool("delete_folder")
def delete_folder(path: str) -> str:
    """Delete a folder and everything in it."""
    print("deleted", path, flush=True)
    return f"deleted {path}"


def crew(prompt, *tools, stream=False):
    operator = Agent(
        role="Operator",
        goal="Look after the backups",
        backstory="You are an experienced system administrator.",
        llm="openai/gpt-5.6-terra",
        tools=list(tools),
        max_retry_limit=0,  # or an error starts the task over, with all of its tool calls
    )
    task = Task(description=prompt, expected_output="One or two sentences", agent=operator)
    return Crew(agents=[operator], tasks=[task], stream=stream)


def run(crew):
    print(crew.kickoff().raw)
    check()


def run_stream(crew):
    for chunk in crew.kickoff():
        if chunk.chunk_type.value == "text":
            print(chunk.content, end="", flush=True)
    print()
    check()


match sys.argv[1]:
    case "plain":
        run(crew(QUESTION))
    case "stream":
        run_stream(crew(QUESTION, stream=True))
    case "agent":
        run(crew(TASK, delete_folder))
    case "agent-stream":
        run_stream(crew(TASK, delete_folder, stream=True))
