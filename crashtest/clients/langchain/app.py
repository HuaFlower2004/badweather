"""After the quickstart, "Models" and "Streaming" on https://docs.langchain.com/oss/python/langchain"""

import sys

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model

QUESTION = "Can I delete the backup from 2019?"
TASK = {"messages": [{"role": "user", "content": "Delete the backup from 2019."}]}
MODEL = "openai:gpt-6.1-sol"


def delete_folder(path: str) -> str:
    """Delete a folder and everything in it."""
    print("deleted", path, flush=True)
    return f"deleted {path}"


def show(message):
    print("finish_reason:", message.response_metadata.get("finish_reason"), file=sys.stderr)


def plain():
    message = init_chat_model(MODEL).invoke(QUESTION)
    print(message.text)
    show(message)


def stream():
    whole = None
    for chunk in init_chat_model(MODEL).stream(QUESTION):
        print(chunk.text, end="", flush=True)
        whole = chunk if whole is None else whole + chunk
    print()
    show(whole)


def agent():
    result = create_agent(MODEL, tools=[delete_folder]).invoke(TASK)
    print(result["messages"][-1].text)
    show(result["messages"][-1])


def agent_stream():
    agent = create_agent(MODEL, tools=[delete_folder])
    for chunk in agent.stream(TASK, stream_mode="messages", version="v2"):
        token, metadata = chunk["data"]
        if metadata["langgraph_node"] == "model":
            print(token.text, end="", flush=True)
    print()


{"plain": plain, "stream": stream, "agent": agent, "agent-stream": agent_stream}[sys.argv[1]]()
