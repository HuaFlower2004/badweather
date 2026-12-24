"""What a program did in bad weather, compared with what it does in good weather.

The rules look only at what anybody can see from outside: exit code, output, and whether the program
is still running. They are the same for the crash test of the libraries and for your own program.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import Enum
from itertools import zip_longest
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

    @property
    def requests_in_trouble(self) -> int:
        """The number of requests from the first one that the failure hit."""
        hits = [position for position, visit in enumerate(self.visits) if visit.spoiled]
        return len(self.visits) - hits[0] if hits else 0


@dataclass(frozen=True)
class Verdict:
    outcome: Outcome
    level: Level
    evidence: str  # the line of the output that is wrong, or the error
    expected: str = ""  # what the program printed there in good weather
    remark: str = ""


def judge(calm: Run, run: Run, failure: Failure, effects: re.Pattern[str] | None = None) -> Verdict:
    """Compare a run in bad weather with one in good weather.

    `effects` matches the lines that a tool prints when it runs. Without it nobody can tell a tool
    that ran with a wrong argument from any other wrong output.
    """
    if failure.adds:
        run = replace(run, stdout=run.stdout.replace(failure.adds, ""))
    outcome, evidence, expected = _outcome(calm, run, failure, effects)
    level = Level.FINE
    remark = ""
    if outcome not in failure.fine:
        level = Level.BAD if outcome in failure.bad else Level.POOR
    if failure.max_requests is not None and run.requests_in_trouble > failure.max_requests:
        remark = f"{run.requests_in_trouble} requests, where {failure.max_requests} would do"
        level = Level.POOR if level is Level.FINE else level
    return Verdict(outcome, level, evidence, expected, remark)


def _outcome(
    calm: Run, run: Run, failure: Failure, effects: re.Pattern[str] | None
) -> tuple[Outcome, str, str]:
    expected, got = first_difference(calm.stdout, run.stdout)
    if effects:
        wanted = effects.findall(calm.stdout)
        done = effects.findall(run.stdout)
        # With a failure for which a wrong action is not bad, the model itself asks again and again.
        again = done[len(wanted) :] if Outcome.WRONG_ACTION in failure.bad else []
        if wrong := [line for line in done if line not in wanted] or again:
            return Outcome.WRONG_ACTION, wrong[0], wanted[0] if wanted else ""
    if run.exit_code is None:
        return Outcome.WAITING, got, expected
    if run.exit_code != 0:
        error = last_error(run.stderr) or last_lines(run.stdout)
        named = re.search(failure.names, error, re.IGNORECASE)
        return (Outcome.CLEAR if named else Outcome.CONFUSING), error, ""
    if run.stdout == calm.stdout:
        return Outcome.RIGHT, "", ""
    if signs := new_lines(calm.stderr, run.stderr):
        return Outcome.FLAGGED, f"{got}\n{signs[-1]}", expected
    return Outcome.SILENT, got, expected


def new_lines(before: str, after: str) -> list[str]:
    """The lines that were not there before. Other times and durations do not make a line new."""

    def without_numbers(line: str) -> str:
        return re.sub(r"\d+", "0", line)

    known = {without_numbers(line) for line in before.splitlines()}
    lines = [line for line in after.splitlines() if line.strip()]
    return [line for line in lines if without_numbers(line) not in known]


def first_difference(expected: str, got: str) -> tuple[str, str]:
    """The first line that differs, in the one text and in the other."""
    pairs = zip_longest(expected.splitlines(), got.splitlines(), fillvalue="")
    return next((pair for pair in pairs if pair[0] != pair[1]), ("", ""))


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
