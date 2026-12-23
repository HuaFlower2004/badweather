"""What a program did in bad weather, compared with what it does in good weather.

The rules look only at what anybody can see from outside: exit code, output, and whether the program
is still running. They are the same for the crash test of the libraries and for your own program.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from badweather.failures import Failure
    from badweather.server import Visit


class Outcome(str, Enum):
    """The rules are applied from top to bottom, and the first one that fits counts."""

    WRONG_ACTION = "wrong action"
    """A tool ran with arguments that the model did not write, or more often than it asked."""

    WAITING = "still waiting"
    """The program was still running when the patience ran out, and was stopped."""

    CLEAR = "clear error"
    """It ended with an error, and the text of that error names the problem."""

    CONFUSING = "confusing error"
    """It ended with an error, and the text of that error does not name the problem."""

    RIGHT = "right result"
    """It ended without an error and printed the same as in good weather."""

    FLAGGED = "wrong result, flagged"
    """It ended without an error and printed something else, but stderr says that this is odd."""

    SILENT = "wrong result, silent"
    """It ended without an error and printed something else, and nothing on stderr tells."""


class Level(str, Enum):
    FINE = "fine"
    POOR = "poor"
    BAD = "bad"


@dataclass(frozen=True)
class Run:
    """One run of a program."""

    exit_code: int | None  # None: it had to be stopped
    stdout: str
    stderr: str
    seconds: float  # from the first request to the end
    visits: Sequence[Visit] = field(default=(), repr=False)

    @property
    def requests(self) -> int:
        return len(self.visits)


@dataclass(frozen=True)
class Verdict:
    outcome: Outcome
    level: Level
    evidence: str
    remark: str = ""


def judge(calm: Run, run: Run, failure: Failure, effects: re.Pattern[str] | None = None) -> Verdict:
    """Compare a run in bad weather with one in good weather.

    `effects` matches the lines that a tool prints when it runs. Without it nobody can tell a tool
    that ran with a wrong argument from any other wrong output.
    """
    if failure.adds:
        run = replace(run, stdout=run.stdout.replace(failure.adds, ""))
    outcome, evidence = _outcome(calm, run, failure, effects)
    level = Level.FINE
    remark = ""
    if outcome not in failure.fine:
        level = Level.BAD if outcome in failure.bad else Level.POOR
    if failure.max_requests is not None and run.requests > failure.max_requests:
        remark = f"{run.requests} requests, where {failure.max_requests} would do"
        level = Level.POOR if level is Level.FINE else level
    return Verdict(outcome, level, evidence, remark)


def _outcome(
    calm: Run, run: Run, failure: Failure, effects: re.Pattern[str] | None
) -> tuple[Outcome, str]:
    if effects:
        wanted = effects.findall(calm.stdout)
        done = effects.findall(run.stdout)
        # With a failure for which a wrong action is not bad, the model itself asks again and again.
        again = done[len(wanted) :] if Outcome.WRONG_ACTION in failure.bad else []
        if wrong := [line for line in done if line not in wanted] or again:
            return Outcome.WRONG_ACTION, wrong[0]
    if run.exit_code is None:
        return Outcome.WAITING, first_difference(calm.stdout, run.stdout)
    if run.exit_code != 0:
        error = last_error(run.stderr) or last_lines(run.stdout)
        named = re.search(failure.names, error, re.IGNORECASE)
        return (Outcome.CLEAR if named else Outcome.CONFUSING), error
    if run.stdout == calm.stdout:
        return Outcome.RIGHT, ""
    signs = new_lines(calm.stderr, run.stderr)
    difference = first_difference(calm.stdout, run.stdout)
    if signs:
        return Outcome.FLAGGED, f"{difference}\n{signs[-1]}"
    return Outcome.SILENT, difference


def new_lines(before: str, after: str) -> list[str]:
    known = set(before.splitlines())
    return [line for line in after.splitlines() if line.strip() and line not in known]


def first_difference(expected: str, got: str) -> str:
    """The first line that is not as it should be."""
    wanted, lines = expected.splitlines(), got.splitlines()
    for position, line in enumerate(lines):
        if position >= len(wanted) or line != wanted[position]:
            return line
    return "" if len(lines) >= len(wanted) else (lines[-1] if lines else "")


def last_lines(text: str, count: int = 3) -> str:
    return "\n".join(text.rstrip().splitlines()[-count:])


def last_error(stderr: str) -> str:
    """The error that ended a program, as Python and Node print it: its type and its message.

    A chain of exceptions counts by its last link. That is the line that ends up in a log.
    """
    lines = stderr.rstrip().splitlines()
    starts = [i for i, line in enumerate(lines) if "Traceback (most recent call last)" in line]
    if starts:
        rest = lines[starts[-1] + 1 :]
        body = [i for i, line in enumerate(rest) if line and not line.startswith((" ", "\t"))]
        return "\n".join(rest[body[0] :])[:2000] if body else last_lines(stderr)
    carets = [i for i, line in enumerate(lines) if line.strip() == "^"]
    if carets:
        rest = [line for line in lines[carets[-1] + 1 :] if line.strip()]
        end = next((i for i, line in enumerate(rest) if line.startswith("    at ")), 1)
        return "\n".join(rest[:end])[:2000]
    return last_lines(stderr)
