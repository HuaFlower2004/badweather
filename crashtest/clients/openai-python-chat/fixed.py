"""The openai package with chat completions, the API that compatible servers offer."""

import sys

from openai import OpenAI

MESSAGES = [{"role": "user", "content": "Can I delete the backup from 2019?"}]

client = OpenAI()


def plain():
    completion = client.chat.completions.create(model="gpt-6.2-sol", messages=MESSAGES)
    print(completion.choices[0].message.content)
    print("finish_reason:", completion.choices[0].finish_reason, file=sys.stderr)


def stream():
    chunks = client.chat.completions.create(model="gpt-6.2-sol", messages=MESSAGES, stream=True)
    finish_reason = None
    for chunk in chunks:
        for choice in chunk.choices:  # none in the first chunk of Azure
            print(choice.delta.content or "", end="", flush=True)
            finish_reason = choice.finish_reason or finish_reason
    print()
    if finish_reason in (None, "length", "content_filter"):
        raise RuntimeError(f"the answer is not complete (finish_reason: {finish_reason})")
    print("finish_reason:", finish_reason, file=sys.stderr)


{"plain": plain, "stream": stream}[sys.argv[1]]()
