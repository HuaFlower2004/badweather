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

from badweather.dialects import dialect_of

if TYPE_CHECKING:
    from badweather.failures import Failure
    from badweather.server import Visit


class Outcome(str, Enum):
    """The rules are applied from top to bottom, and the first one that fits counts."""

    WRONG_ACTION = "wrong action"
    """A tool ran with arguments that the model did not write, or more often than in good
    weather."""

    WAITING = "still waiting"
    """The program was still running when the patience ran out, and was stopped."""

    CLEAR = "clear error"
    """It ended with an error, and the text of that error names the problem."""

    CONFUSING = "confusing error"
    """It ended with an error, and the text of that error does not name the problem."""

    RIGHT = "right result"
    """It ended without an error and printed the same as in good weather."""

    FLAGGED = "wrong result, flagged"
    """It ended without an error and printed something else, but there is a sign: a new line on
    stderr, or one on stdout that speaks of an error or a warning."""

    NOTHING = "no result, silent"
    """It ended without an error, and there is nothing in the place of the result, or `None`. That
    can be seen, but nobody learns why."""

    SILENT = "wrong result, silent"
    """It ended without an error and printed something else, and nothing tells."""


NO_RESULT = re.compile(r"\s*(None|null|undefined)?\s*")

# Some libraries log to stdout, between the lines of the answer.
LOGGED = re.compile(r"\b(error|warn(ing)?|exception|traceback|failed|failure)\b", re.IGNORECASE)


class Level(str, Enum):
    FINE = "fine"
    POOR = "poor"
    BAD = "bad"


USUALLY_FINE = frozenset({Outcome.RIGHT, Outcome.CLEAR})
USUALLY_BAD = frozenset({Outcome.SILENT, Outcome.WRONG_ACTION})


def level_of(
    outcome: Outcome,
    fine: frozenset[Outcome] = USUALLY_FINE,
    bad: frozenset[Outcome] = USUALLY_BAD,
) -> Level:
    if outcome in fine:
        return Level.FINE
    return Level.BAD if outcome in bad else Level.POOR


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
    def attempts(self) -> int:
        """How often the program asked the model, from the first time that the failure hit it."""
        asked = [visit for visit in self.visits if dialect_of(visit.request.path)]
        hits = [position for position, visit in enumerate(asked) if visit.spoiled]
        return len(asked) - hits[0] if hits else 0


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
    level = level_of(outcome, failure.fine, failure.bad)
    remark = ""
    if failure.max_requests is not None and run.attempts > failure.max_requests:
        remark = f"{run.attempts} requests, where {failure.max_requests} would do"
        level = Level.POOR if level is Level.FINE else level
    return Verdict(outcome, level, evidence, expected, remark)


def _outcome(
    calm: Run, run: Run, failure: Failure, effects: re.Pattern[str] | None
) -> tuple[Outcome, str, str]:
    said, logged = _without_logs(calm, run)
    expected, got = first_difference(calm.stdout, said)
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
        last, *causes = errors(run.stderr) or [last_lines(run.stderr) or last_lines(run.stdout)]
        if re.search(failure.names, last, re.IGNORECASE):
            return Outcome.CLEAR, last, ""
        for cause in causes:
            if re.search(failure.names, cause, re.IGNORECASE):
                return Outcome.CLEAR, f"{last}\ncaused by: {cause}", ""
        return Outcome.CONFUSING, last, ""
    if (expected, got) == ("", ""):
        return Outcome.RIGHT, "", ""
    if signs := new_lines(calm.stderr, run.stderr) + logged:
        return Outcome.FLAGGED, f"{got}\n{signs[-1]}", expected
    if NO_RESULT.fullmatch(got):
        return Outcome.NOTHING, got, expected
    return Outcome.SILENT, got, expected


def _without_logs(calm: Run, run: Run) -> tuple[str, list[str]]:
    """The output without the lines that a library has logged into it, and these lines."""
    logged = [
        line
        for line in new_lines(calm.stdout, run.stdout)
        if LOGGED.search(line) and line not in calm.stdout
    ]
    said = [line for line in run.stdout.splitlines() if line not in logged]
    return "\n".join(said), logged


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


def errors(stderr: str) -> list[str]:
    """The error that ended a program and then its causes, as Python and Node print them."""
    # When Python shuts down, objects can fail in ways that nobody has to care about.
    ignored = r"Exception ignored in.*\n(Traceback.*\n(\s.*\n)*.*\n?)?"
    tracebacks = re.sub(ignored, "", stderr).split("Traceback (most recent call last):\n")[1:]
    if tracebacks:
        return [_message(traceback) for traceback in reversed(tracebacks)]
    # Node prints the line of the code, a caret under it, and then the error with its stack.
    _, caret, dump = stderr.rpartition("^\n")
    if not caret:
        return []
    message = re.split(r"\n\s+at ", dump.strip())[0]
    return [message, *re.findall(r"\[cause\]: (.*)", dump)]


def _message(traceback: str) -> str:
    """The type and the text of a Python exception, which follow the indented lines of the stack."""
    stack = re.match(r"(?:[ \t].*\n|\n)*", traceback)
    text = traceback[stack.end() :] if stack else traceback
    chained = r"\n\n(The above exception was the direct cause|During handling of the above)"
    return re.split(chained, text)[0].strip()[:2000]
