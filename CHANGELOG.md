# Changelog

## 0.1.0

First release.

- `badweather serve FAILURE` is a local API for OpenAI chat completions, OpenAI responses and Anthropic messages that
  fails in one of 29 ways, down to single packets and to how the connection ends.
- `badweather record -- COMMAND` runs a program against the real API and keeps the conversation, without the keys.
- `badweather run -- COMMAND` runs it again once per failure and answer, without the real API, and compares the result
  with a good run. The exit code is 1 if something went wrong without a word.
- `badweather list` says what each failure sends, where it was seen, and what a good client does.
- A pytest fixture, `bad_weather`.
- The crash test: 17 libraries in 33 situations, with the programs, the outputs, the reasons and what helps.
- Python 3.10 to 3.14, no dependencies.
