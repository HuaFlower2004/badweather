"""What the terminal shows."""

from __future__ import annotations

import os
import textwrap
from collections.abc import Iterator, Sequence
from typing import TextIO

from badweather.failures import Failure
from badweather.runner import Case, Runner
from badweather.server import Visit
from badweather.verdict import Level, Run
from badweather.wire import HangUp, Send, Wait

SYMBOLS = {Level.FINE: "✓", Level.POOR: "!", Level.BAD: "✗"}
COLOURS = {Level.FINE: "32", Level.POOR: "33", Level.BAD: "1;31"}
WIDTH = 100


class Paint:
    """Colours for a terminal, and nothing for a file or a pipe."""

    def __init__(self, out: TextIO) -> None:
        forced = os.environ.get("FORCE_COLOR")
        self.on = bool(forced) or (out.isatty() and not os.environ.get("NO_COLOR"))

    def __call__(self, code: str, text: str) -> str:
        return f"\x1b[{code}m{text}\x1b[0m" if self.on and text else text

    def dim(self, text: str) -> str:
        return self("2", text)

    def bold(self, text: str) -> str:
        return self("1", text)


def opening(runner: Runner, steps: int, failures: int, paint: Paint) -> str:
    source = "built-in conversation" if runner.recording is None else "recording"
    answers = _count(len(runner.turns), "answer")
    return (
        f"{answers} from the {source}, {runner.calm.seconds:.1f} s in good weather. "
        f"{_count(failures, 'failure')} in {_count(steps, 'run')}:\n"
    )


def line(cases: Sequence[Case], answers: int, paint: Paint) -> str:
    """One failure: its worst case, and the evidence if that one is bad."""
    case = min(cases, key=lambda c: (list(Level)[::-1].index(c.verdict.level), c.at))
    verdict = case.verdict
    colour = COLOURS[verdict.level]
    where = f"answer {case.at}" if answers > 1 and verdict.level is not Level.FINE else ""
    text = (
        f"  {paint(colour, SYMBOLS[verdict.level])} {case.failure.id:18}"
        f"{paint(colour, f'{verdict.outcome.value:22}')}"
        f"{paint.dim(f'{case.run.seconds:5.1f} s   {where:11}{case.failure.title}')}"
    )
    details = []
    if verdict.level is Level.BAD:
        got, *signs = verdict.evidence.splitlines() or [""]
        details = [
            f"expected  {verdict.expected or '(nothing)'}",
            f"got       {got or '(nothing)'}",
        ]
        details += [f"stderr    {sign}" for sign in signs]
    elif verdict.level is Level.POOR:
        details = [verdict.remark or verdict.evidence.strip().split("\n")[0]]
    return "\n".join([text, *(f"      {_short(detail)}" for detail in details if detail)])


def closing(cases: Sequence[Case], command: str, paint: Paint) -> str:
    bad = [case for case in cases if case.verdict.level is Level.BAD]
    if not bad:
        return "\n" + paint.bold("Nothing went wrong without a word.")
    names = list(dict.fromkeys(case.failure.id for case in bad))
    again = f"badweather run --only {bad[0].failure.id} --at {bad[0].at} --show -- {command}"
    return "\n".join(
        [
            "",
            paint("1;31", f"{_count(len(names), 'failure')} went wrong without a word: ")
            + ", ".join(names),
            f"To see all of the first one:  {paint.bold(again)}",
        ]
    )


def explanation(failure: Failure) -> str:
    """Everything that there is to know about a failure."""
    paragraphs = [
        f"{failure.id}: {failure.title}",
        f"What is sent: {failure.sends}",
        f"What a good client does: {failure.good}",
        *(f"{source.says}\n  {source.url}" for source in failure.sources),
    ]
    return "\n\n".join(
        "\n".join(
            each if each.startswith("  ") else textwrap.fill(each, WIDTH)
            for each in paragraph.splitlines()
        )
        for paragraph in paragraphs
    )


def full(run: Run, with_bytes: bool = True) -> Iterator[str]:
    """The output of a program, its requests, and the bytes that it got."""
    for name, text in (("stdout", run.stdout), ("stderr", shortened(run.stderr, 1000))):
        yield from (f"  {name} | {each}" for each in text.splitlines())
    start = run.visits[0].at if run.visits else 0.0
    for visit in run.visits[:12]:
        answer = f"answer {visit.turn.number}" if visit.turn else "no question"
        yield f"  {visit.at - start:5.2f} s  {visit.request.path}  {answer}  {visit.end}"
        if with_bytes and visit.spoiled:
            yield from _bytes(visit, start)


def shortened(text: str, size: int) -> str:
    """Both ends of a long text: Python prints an error last, Node prints it first."""
    if len(text) <= size:
        return text
    head, tail = text[: size // 2], text[-size // 2 :]
    return "\n".join([head.rpartition("\n")[0] or head, "  […]", tail.partition("\n")[2] or tail])


def _bytes(visit: Visit, start: float) -> Iterator[str]:
    for at, step in visit.sent[:60]:
        if isinstance(step, Send):
            what = repr(step.data.decode("utf-8", "backslashreplace"))[1:-1]
        elif isinstance(step, Wait):
            what = "(nothing more)" if step.seconds > 1e5 else f"(nothing for {step.seconds:g} s)"
        elif isinstance(step, HangUp):
            what = "(RST)" if step.reset else "(FIN)"
        yield f"    {at - start:5.2f} s  {what}"


def _short(text: str) -> str:
    return text if len(text) <= WIDTH else text[: WIDTH - 1] + "…"


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"
