"""A small client with a manner to choose, so that every possible outcome can be seen.

python program.py careful|careless|polite|crashing|chatty|random
"""

from __future__ import annotations

import json
import os
import random
import sys
import urllib.request

manner = sys.argv[1]
TOOL = {"type": "function", "function": {"name": "delete_folder", "parameters": {}}}


def ask(messages: list[dict], **more: object) -> tuple[str, str, bool]:
    """The text, the arguments of a tool call, and whether the stream came to its end."""
    body = {"model": "m", "messages": messages, "stream": True, **more}
    request = urllib.request.Request(
        os.environ["OPENAI_BASE_URL"] + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={"authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
    )
    text = arguments = ""
    done = False
    with urllib.request.urlopen(request) as answer:
        for line in answer:
            if line.startswith(b"data: [DONE]"):
                done = True
            elif line.startswith(b"data: {"):
                for choice in json.loads(line[6:])["choices"]:
                    text += choice["delta"].get("content") or ""
                    for call in choice["delta"].get("tool_calls", []):
                        arguments += call["function"]["arguments"]
    return text, arguments, done


def tool_agent() -> None:
    """Runs a tool with whatever arrived of its arguments."""
    task = [{"role": "user", "content": "Delete the backup from 2019."}]
    _, arguments, _ = ask(task, tools=[TOOL])
    path = json.loads(arguments if arguments.endswith("}") else arguments + '"}')["path"]
    print("deleted", path)
    print(ask([*task, {"role": "tool", "content": f"deleted {path}"}], tools=[TOOL])[0])


def main() -> None:
    if manner == "agent":
        tool_agent()
        return
    question = "What do you say?" if manner != "random" else f"It is {random.random()}."
    text, _, done = ask([{"role": "user", "content": question}])
    if not done and manner == "careful":
        raise ConnectionError("the stream ended without [DONE]")
    if not done and manner == "crashing":
        raise KeyError("choices")
    if not done and manner == "polite":
        print("warning: this is not the whole answer", file=sys.stderr)
    if manner == "random":
        print("a random number:", random.random())
    if manner == "chatty":
        print("a random word:", random.choice("abcdefghijklmnopqrstuvwxyz") * random.randint(1, 99))
    print(text)


main()
