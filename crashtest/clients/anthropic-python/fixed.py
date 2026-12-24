"""After "Streaming messages" and "Tool runner" on https://platform.claude.com/docs"""

import sys

from anthropic import Anthropic, beta_tool

QUESTION = [{"role": "user", "content": "Can I delete the backup from 2019?"}]
TASK = [{"role": "user", "content": "Delete the backup from 2019."}]
MODEL = {"model": "claude-opus-5-6", "max_tokens": 1024}

client = Anthropic()


@beta_tool
def delete_folder(path: str) -> str:
    """Delete a folder and everything in it.

    Args:
        path: The folder
    """
    print("deleted", path, flush=True)
    return f"deleted {path}"


def show(message):
    for block in message.content:
        if block.type == "text":
            print(block.text)
    print("stop_reason:", message.stop_reason, file=sys.stderr)


def plain():
    show(client.messages.create(**MODEL, messages=QUESTION))


def stream():
    with client.messages.stream(**MODEL, messages=QUESTION) as events:
        for text in events.text_stream:
            print(text, end="", flush=True)
    print()
    check(events.current_message_snapshot)


def check(message):
    if message.stop_reason in (None, "max_tokens", "refusal"):
        raise RuntimeError(f"the answer is not complete (stop_reason: {message.stop_reason})")
    print("stop_reason:", message.stop_reason, file=sys.stderr)


def agent():
    runner = client.beta.messages.tool_runner(
        **MODEL, tools=[delete_folder], messages=TASK, max_iterations=10
    )
    message = runner.until_done()
    show(message)
    check(message)


def agent_stream():
    runner = client.beta.messages.tool_runner(
        **MODEL, tools=[delete_folder], messages=TASK, stream=True, max_iterations=10
    )
    for events in runner:
        for text in events.text_stream:
            print(text, end="", flush=True)
        check(events.current_message_snapshot)
    print()


{"plain": plain, "stream": stream, "agent": agent, "agent-stream": agent_stream}[sys.argv[1]]()
