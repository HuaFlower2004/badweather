"""The command `badweather`."""

from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from itertools import groupby
from pathlib import Path

from badweather import report
from badweather.failures import CATALOGUE, Failure
from badweather.process import addresses, surroundings
from badweather.recorder import ANTHROPIC, OPENAI, Recorder
from badweather.recording import FILE, BadRecording, Exchange, load, save
from badweather.replay import Replay
from badweather.runner import Case, Runner, Unusable
from badweather.server import Server
from badweather.verdict import Level

EXAMPLES = """\
examples:
  badweather serve cut-stream --port 8080     an API that breaks off every answer in the middle
  badweather record -- python agent.py        run a program against the real API, and record it
  badweather run -- python agent.py           run it once per failure, without the real API
  badweather list cut-stream                  what is sent, and what a good client does
"""


def main(arguments: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    options = _parser().parse_args(arguments)
    try:
        return int(options.do(options))
    except (BadRecording, Unusable) as problem:
        print(f"badweather: {problem}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="badweather",
        description="A local LLM API that fails on purpose.",
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    each = commands.add_parser("list", help="show the failures, or everything about one of them")
    each.add_argument("failure", nargs="?", type=_failure, metavar="FAILURE")
    each.set_defaults(do=_list)

    serve = commands.add_parser("serve", help="start the API with one failure")
    serve.add_argument("failure", nargs="?", type=_failure, metavar="FAILURE")
    serve.add_argument("--port", type=int, default=8080)
    _add_place(serve)
    serve.set_defaults(do=_serve)

    record = commands.add_parser("record", help="run a program against the real API and record it")
    record.add_argument("--recording", type=Path, default=FILE, metavar="FILE")
    _add_command(record)
    record.set_defaults(do=_record)

    run = commands.add_parser("run", help="run a program once per failure and compare the results")
    run.add_argument("--only", type=_failures, default=[], metavar="FAILURE[,FAILURE]")
    run.add_argument("--quick", action="store_true", help="hit only the first and the last answer")
    run.add_argument("--show", action="store_true", help="show the output, the requests, the bytes")
    run.add_argument(
        "--patience",
        type=float,
        default=60,
        metavar="SECONDS",
        help="stop a program that is still running after this time (default: 60)",
    )
    run.add_argument(
        "--action",
        type=_regex,
        metavar="REGEX",
        help="output lines that stand for something done, such as 'deleted .*'",
    )
    run.add_argument(
        "--ignore",
        type=_regex,
        metavar="REGEX",
        help="output that is different in each run and means nothing",
    )
    _add_place(run)
    _add_command(run)
    run.set_defaults(do=_run)
    return parser


def _add_place(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--at", type=int, metavar="N", help="hit only the Nth answer")
    parser.add_argument(
        "--recording",
        type=Path,
        metavar="FILE",
        help=f"the conversation to replay (default: {FILE.as_posix()} if there is one)",
    )


def _add_command(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("command", nargs="+", metavar="-- COMMAND", help="your program")


def _failure(name: str) -> Failure:
    if name not in CATALOGUE:
        near = [id for id in CATALOGUE if name in id or id in name]
        hint = f"Do you mean {near[0]}?" if near else "`badweather list` shows them all."
        raise argparse.ArgumentTypeError(f"there is no failure {name!r}. {hint}")
    return CATALOGUE[name]


def _failures(names: str) -> list[Failure]:
    return [_failure(name.strip()) for name in names.split(",")]


def _regex(pattern: str) -> re.Pattern[str]:
    try:
        return re.compile(pattern)
    except re.error as problem:
        raise argparse.ArgumentTypeError(
            f"{pattern!r} is no regular expression: {problem}"
        ) from None


def _list(options: argparse.Namespace) -> int:
    if options.failure:
        print(report.explanation(options.failure))
        return 0
    paint = report.Paint(sys.stdout)
    for group, failures in groupby(CATALOGUE.values(), lambda failure: failure.group):
        print(paint.bold(group.value))
        for failure in failures:
            print(f"  {failure.id:18}{failure.title}")
        print()
    print("badweather list FAILURE    what is sent, and what a good client does")
    return 0


def _serve(options: argparse.Namespace) -> int:
    recording = _recording(options.recording)
    conversation = Replay(recording) if recording else None
    try:
        server = Server(options.failure, conversation, options.at, options.port).__enter__()
    except (OSError, OverflowError) as problem:
        raise Unusable(f"Port {options.port} cannot be used: {problem}") from None
    try:
        if options.failure:
            print(f"{options.failure.id}: {options.failure.sends}\n")
        for name, value in addresses(server).items():
            print(_assignment(name, value))
        print("\nAny key will do. Ctrl-C stops the server.\n", flush=True)
        seen = 0
        while True:
            for visit in server.visits[seen:]:
                seen += 1
                weather = options.failure.id if visit.spoiled else "a good answer"
                if visit.turn is None:
                    weather = "not a question to the model"
                print(f"{time.strftime('%H:%M:%S')}  {visit.request.path}  {weather}", flush=True)
            time.sleep(0.1)
    finally:
        server.__exit__()


def _record(options: argparse.Namespace) -> int:
    recorder = Recorder(
        os.environ.get("OPENAI_BASE_URL") or OPENAI,
        os.environ.get("ANTHROPIC_BASE_URL") or ANTHROPIC,
    )
    with recorder:
        result = subprocess.run(_found(options.command), env=surroundings(recorder), check=False)
    exchanges = recorder.exchanges
    if not exchanges:
        raise Unusable(
            "Nothing was recorded, because the program never came to badweather. It has to take "
            "the address of the API from OPENAI_BASE_URL or ANTHROPIC_BASE_URL."
        )
    save(options.recording, exchanges, recorder.secrets)
    answers = sum(1 for e in exchanges if e.dialect and e.reply.status == 200)
    print(
        f"\nbadweather: recorded {answers} of {len(exchanges)} requests as answers of a model, in "
        f"{options.recording.as_posix()}. Your prompts are in there, your keys are not.",
        file=sys.stderr,
    )
    return result.returncode


def _run(options: argparse.Namespace) -> int:
    paint = report.Paint(sys.stdout)
    runner = Runner(
        _found(options.command),
        _recording(options.recording),
        options.patience,
        options.action,
        options.ignore,
    )
    plan = runner.plan(options.only, options.quick)
    if options.at:
        plan = [(failure, at) for failure, at in plan if at == options.at]
    if not plan:
        raise Unusable("None of these failures can happen to the answers that the program gets.")
    names = {failure.id for failure, _ in plan}
    print(report.opening(runner, len(plan), len(names), paint), flush=True)
    seen: list[Case] = []
    for failure, cases in groupby(runner.cases(plan), lambda case: case.failure):
        if not seen or failure.group is not seen[-1].failure.group:
            print(paint.bold(failure.group.value))
        hits = list(cases)
        seen += hits
        print(report.line(hits, len(runner.turns), paint), flush=True)
        if options.show:
            for case in hits:
                print("\n".join(report.full(case.run)))
    print(report.closing(seen, _typed(options.command), paint))
    return int(any(case.verdict.level is Level.BAD for case in seen))


def _recording(file: Path | None) -> list[Exchange] | None:
    if file is None and not FILE.exists():
        return None
    return load(file or FILE)


def _found(command: list[str]) -> list[str]:
    """The command with the full path of its program. Windows does not find `npx.cmd` by `npx`."""
    program = shutil.which(command[0])
    if program is None:
        raise Unusable(f"There is no program called {command[0]!r}.")
    return [program, *command[1:]]


def _typed(command: list[str]) -> str:
    """The command as one would type it, with quotes around a path that has a space in it."""
    return subprocess.list2cmdline(command) if sys.platform == "win32" else shlex.join(command)


def _assignment(name: str, value: str) -> str:
    """A line for the shell of the user."""
    if sys.platform == "win32" and not os.environ.get("MSYSTEM"):
        return f'$env:{name} = "{value}"'
    return f"export {name}={value}"


if __name__ == "__main__":
    sys.exit(main())
