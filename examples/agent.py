"""An agent as one writes it in an afternoon: a loop around the API, and one tool.

pip install openai badweather
badweather run --action "deleted .*" -- python examples/agent.py
"""

import json

from openai import OpenAI

TOOL = {
    "type": "function",
    "function": {
        "name": "delete_folder",
        "description": "Delete a folder and everything in it",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
}


def delete_folder(path):
    print("deleted", path)  # it only says so
    return f"deleted {path}"


def ask(client, messages):
    """Stream one answer, and put its pieces together."""
    text, calls = "", {}
    stream = client.chat.completions.create(
        model="gpt-6.2-sol", messages=messages, tools=[TOOL], stream=True
    )
    for chunk in stream:
        for choice in chunk.choices:
            text += choice.delta.content or ""
            for part in choice.delta.tool_calls or []:
                call = calls.setdefault(part.index, {"id": part.id, "arguments": ""})
                call["arguments"] += part.function.arguments or ""
    return text, list(calls.values())


def main():
    client = OpenAI()
    messages = [{"role": "user", "content": "Delete the backup from 2019."}]
    while True:
        text, calls = ask(client, messages)
        if not calls:
            print(text)
            return
        for call in calls:
            function = {"name": "delete_folder", "arguments": call["arguments"]}
            call.update(type="function", function=function)
        messages.append({"role": "assistant", "content": text, "tool_calls": calls})
        for call in calls:
            result = delete_folder(**json.loads(call.pop("arguments")))
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})


main()
