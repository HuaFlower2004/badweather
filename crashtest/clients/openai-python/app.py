"""After the README of https://github.com/openai/openai-python"""

import sys

from openai import OpenAI

QUESTION = "Can I delete the backup from 2019?"

client = OpenAI()


def plain():
    response = client.responses.create(model="gpt-6.2-sol", input=QUESTION)
    print(response.output_text)
    print("status:", response.status, file=sys.stderr)


def stream():
    for event in client.responses.create(model="gpt-6.2-sol", input=QUESTION, stream=True):
        if event.type == "response.output_text.delta":
            print(event.delta, end="", flush=True)
        elif event.type in (
            "response.completed",
            "response.incomplete",
            "response.failed",
            "error",
        ):
            print("last event:", event.type, file=sys.stderr)
    print()


{"plain": plain, "stream": stream}[sys.argv[1]]()
