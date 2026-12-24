"""Run a program once for each failure at each answer, and compare it with a good run."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace

from badweather.conversation import Builtin, Conversation, Turn
from badweather.failures import CATALOGUE, Failure
from badweather.process import run_program, surroundings
from badweather.recording import Exchange
from badweather.replay import Replay
from badweather.server import Server
from badweather.verdict import Run, Verdict, first_difference, judge

# What changes from one run to the next and means nothing: times, durations, random ids.
VARIABLE = re.compile(r"\b[0-9a-f]{8}[0-9a-f-]*\b|\d+")


class Unusable(Exception):
    """The program cannot be tested like this. The message says why, and what to do."""


@dataclass(frozen=True)
class Case:
    failure: Failure
    at: int  # the answer that it hits
    run: Run
    verdict: Verdict


@dataclass
class Runner:
    command: Sequence[str]
    recording: Sequence[Exchange] | None = None  # None: the built-in conversation
    patience: float = 60
    action: re.Pattern[str] | None = None  # lines of the output that stand for something done
    ignore: re.Pattern[str] | None = None  # parts of the output that differ and mean nothing
    calm: Run = field(init=False)
    _variable: bool = field(init=False, default=False)

    def __post_init__(self) -> None:
        self.calm = self._good_run()

    @property
    def turns(self) -> list[Turn]:
        """The answers that the program gets, in their order."""
        seen = {visit.turn.number: visit.turn for visit in self.calm.visits if visit.turn}
        return [seen[number] for number in sorted(seen)]

    def plan(
        self, failures: Sequence[Failure] = (), quick: bool = False
    ) -> list[tuple[Failure, int]]:
        """Which failure hits which answer. Some can only happen to a stream, or to a tool call."""
        steps = []
        for failure in failures or CATALOGUE.values():
            places = [turn.number for turn in self.turns if failure.needs(turn)]
            if quick and places:
                places = sorted({places[0], places[-1]})
            steps += [(failure, at) for at in places]
        return steps

    def cases(self, plan: Sequence[tuple[Failure, int]]) -> Iterator[Case]:
        calm = self._comparable(self.calm)
        for failure, at in plan:
            run = self._run(failure, at)
            verdict = judge(calm, self._comparable(run), failure, self.action)
            yield Case(failure, at, run, verdict)

    def _good_run(self) -> Run:
        """Run the program twice without a failure, to learn what of its output is not constant."""
        first = self._run()
        if first.exit_code != 0:
            how = "did not end" if first.exit_code is None else f"ended with {first.exit_code}"
            raise Unusable(f"The program {how} although nothing went wrong.\n\n{first.stderr}")
        if not first.requests:
            raise Unusable(
                "The program never came to badweather. It has to take the address of the API from "
                "OPENAI_BASE_URL or ANTHROPIC_BASE_URL, as the SDKs do if you do not pass one."
            )
        if not any(visit.turn for visit in first.visits):
            paths = ", ".join(sorted({visit.request.path for visit in first.visits}))
            raise Unusable(f"The program asked for {paths}, and that is not known here.")
        second = self._run()
        self._variable = self._comparable(first).stdout != self._comparable(second).stdout
        before, after = self._comparable(first).stdout, self._comparable(second).stdout
        if before != after:
            line, other = first_difference(before, after)
            raise Unusable(
                "The program prints something else each time, even if nothing goes wrong:\n\n"
                f"  {line}\n  {other}\n\n"
                "Name the part that may change with --ignore REGEX."
            )
        return first

    def _run(self, failure: Failure | None = None, at: int | None = None) -> Run:
        with Server(failure, self._conversation(), at) as server:
            return run_program(self.command, server, _with_dummy_keys(server), None, self.patience)

    @property
    def _conversation(self) -> Callable[[], Conversation]:
        recording = self.recording
        return Builtin if recording is None else lambda: Replay(recording)

    def _comparable(self, run: Run) -> Run:
        def clean(text: str) -> str:
            if self.ignore:
                text = self.ignore.sub("", text)
            return VARIABLE.sub("0", text) if self._variable else text

        return replace(run, stdout=clean(run.stdout), stderr=clean(run.stderr))


def _with_dummy_keys(server: Server) -> dict[str, str]:
    """No real key is needed here, so that none can end up in the output of a program."""
    keys = {"OPENAI_API_KEY": "sk-badweather", "ANTHROPIC_API_KEY": "sk-ant-badweather"}
    return {**surroundings(server), **keys}
