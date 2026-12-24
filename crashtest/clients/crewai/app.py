"""After "Quickstart" and "Streaming Crew Execution" on https://docs.crewai.com"""

import sys

from crewai import Agent, Crew, Task
from crewai.tools import tool

QUESTION = "Can I delete the backup from 2019?"
TASK = "Delete the backup from 2019."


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
    )
    task = Task(description=prompt, expected_output="One or two sentences", agent=operator)
    return Crew(agents=[operator], tasks=[task], stream=stream)


def run(crew):
    print(crew.kickoff().raw)


def run_stream(crew):
    for chunk in crew.kickoff():
        if chunk.chunk_type.value == "text":
            print(chunk.content, end="", flush=True)
    print()


match sys.argv[1]:
    case "plain":
        run(crew(QUESTION))
    case "stream":
        run_stream(crew(QUESTION, stream=True))
    case "agent":
        run(crew(TASK, delete_folder))
    case "agent-stream":
        run_stream(crew(TASK, delete_folder, stream=True))
