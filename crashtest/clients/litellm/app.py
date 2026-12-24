"""After the README of https://github.com/BerriAI/litellm"""

import sys

from litellm import completion

MODEL = "openai/gpt-6.1-sol"
MESSAGES = [{"role": "user", "content": "Can I delete the backup from 2019?"}]


def plain():
    response = completion(model=MODEL, messages=MESSAGES)
    print(response.choices[0].message.content)
    print("finish_reason:", response.choices[0].finish_reason, file=sys.stderr)


def stream():
    for chunk in completion(model=MODEL, messages=MESSAGES, stream=True):
        for choice in chunk.choices:  # none in the first chunk of Azure
            print(choice.delta.content or "", end="", flush=True)
            if choice.finish_reason:
                print("finish_reason:", choice.finish_reason, file=sys.stderr)
    print()


{"plain": plain, "stream": stream}[sys.argv[1]]()
