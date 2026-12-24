"""After the quickstart, "Models" and "Streaming" on https://docs.langchain.com/oss/python/langchain"""

import sys

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware, after_model
from langchain.chat_models import init_chat_model

QUESTION = "Can I delete the backup from 2019?"
TASK = {"messages": [{"role": "user", "content": "Delete the backup from 2019."}]}
MODEL = "openai:gpt-6.1-sol"


def delete_folder(path: str) -> str:
    """Delete a folder and everything in it."""
    print("deleted", path, flush=True)
    return f"deleted {path}"


def check(message):
    """Raise if the answer was cut off, and with it perhaps the arguments of a tool call."""
    reason = message.response_metadata.get("finish_reason")
    if reason in (None, "length", "content_filter", "incomplete"):
        raise RuntimeError(f"the answer is not complete (finish_reason: {reason})")
    if message.invalid_tool_calls:
        raise RuntimeError(f"the arguments are not valid JSON: {message.invalid_tool_calls}")


@after_model
def check_before_tools_run(state, runtime):
    check(state["messages"][-1])


limit = ModelCallLimitMiddleware(run_limit=10, exit_behavior="error")  # without: 9,999 steps
MIDDLEWARE = [check_before_tools_run, limit]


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
    check(whole)
    show(whole)


def agent():
    result = create_agent(MODEL, tools=[delete_folder], middleware=MIDDLEWARE).invoke(TASK)
    print(result["messages"][-1].text)
    show(result["messages"][-1])


def agent_stream():
    agent = create_agent(MODEL, tools=[delete_folder], middleware=MIDDLEWARE)
    for chunk in agent.stream(TASK, stream_mode="messages", version="v2"):
        token, metadata = chunk["data"]
        if metadata["langgraph_node"] == "model":
            print(token.text, end="", flush=True)
    print()


{"plain": plain, "stream": stream, "agent": agent, "agent-stream": agent_stream}[sys.argv[1]]()
