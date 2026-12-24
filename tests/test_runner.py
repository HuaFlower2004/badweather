"""Programs in bad weather: every outcome, seen from a real process."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

from badweather.failures import CATALOGUE
from badweather.runner import Runner, Unusable
from badweather.verdict import Level, Outcome, Run, judge

PROGRAM = Path(__file__).with_name("program.py")


def run(manner: str, failure: str, **options: object):
    runner = Runner([sys.executable, str(PROGRAM), manner], **options)
    return next(runner.cases(runner.plan([CATALOGUE[failure]])))


@pytest.mark.parametrize(
    ("manner", "outcome", "level"),
    [
        ("careful", Outcome.CLEAR, Level.FINE),
        ("crashing", Outcome.CONFUSING, Level.POOR),
        ("polite", Outcome.FLAGGED, Level.POOR),
        ("careless", Outcome.SILENT, Level.BAD),
    ],
)
def test_four_ways_to_meet_a_cut_stream(manner, outcome, level):
    verdict = run(manner, "cut-stream").verdict
    assert (verdict.outcome, verdict.level) == (outcome, level)


def test_the_evidence_is_the_line_that_differs():
    verdict = run("careless", "cut-stream").verdict
    assert verdict.expected == "Yes, you can delete it. But copy Zoë's photos first."
    assert verdict.evidence == "Yes, you can delete it. "


def test_no_result_is_not_as_bad_as_a_wrong_one():
    verdict = run("careless", "empty").verdict
    assert (verdict.outcome, verdict.level) == (Outcome.NOTHING, Level.POOR)


def test_a_wrong_action_is_more_than_a_wrong_result():
    action = re.compile("deleted .*")
    verdict = run("agent", "cut-stream", action=action).verdict
    assert (verdict.outcome, verdict.evidence) == (Outcome.WRONG_ACTION, "deleted /backups")
    assert verdict.expected == "deleted /backups/2019"
    assert run("agent", "cut-stream").verdict.outcome is Outcome.SILENT


def test_a_program_that_hangs_is_stopped():
    case = run("careful", "stall", patience=1.5)
    assert case.verdict.outcome is Outcome.WAITING
    assert case.run.exit_code is None
    assert 1.5 <= case.run.seconds < 10


def test_an_unusual_stream_is_no_reason_to_fail():
    assert run("careful", "comments").verdict.outcome is Outcome.RIGHT
    assert run("careful", "line-separator").verdict.outcome is Outcome.RIGHT


def test_an_error_about_a_legal_stream_is_not_clear():
    calm, broken = Run(0, "Yes.", "", 1), Run(1, "", "IndexError: list index out of range", 1)
    verdict = judge(calm, broken, CATALOGUE["extra-event"])
    assert (verdict.outcome, verdict.level) == (Outcome.CONFUSING, Level.POOR)


def test_the_plan_leaves_out_what_cannot_happen():
    runner = Runner([sys.executable, str(PROGRAM), "agent"])
    plan = [(failure.id, at) for failure, at in runner.plan()]
    assert ("bad-json", 1) in plan
    assert ("bad-json", 2) not in plan, "the second answer calls no tool"
    assert [at for id, at in plan if id == "cut-stream"] == [1, 2]
    plain = Runner([sys.executable, str(PROGRAM), "careful"])
    assert "bad-json" not in {failure.id for failure, _ in plain.plan()}


def test_numbers_that_change_by_themselves_do_not_count():
    assert run("random", "comments").verdict.outcome is Outcome.RIGHT
    assert run("random", "cut-stream").verdict.outcome is Outcome.SILENT


def test_other_things_that_change_have_to_be_named():
    with pytest.raises(Unusable, match="--ignore"):
        run("chatty", "comments")
    ignore = re.compile("a random word: .*")
    assert run("chatty", "comments", ignore=ignore).verdict.outcome is Outcome.RIGHT


@pytest.mark.parametrize(
    ("code", "message"),
    [("raise SystemExit(3)", "ended with 3"), ("print('hello')", "never came to badweather")],
)
def test_a_program_that_cannot_be_tested_is_told_why(code, message):
    with pytest.raises(Unusable, match=message):
        Runner([sys.executable, "-c", code])


def test_a_second_run_sees_the_same():
    first, second = (run("careless", "length") for _ in range(2))
    assert first.verdict == second.verdict
    assert [v.bytes_sent for v in first.run.visits] == [v.bytes_sent for v in second.run.visits]
