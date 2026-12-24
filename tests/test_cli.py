"""The command line: what it says when something is wrong, and the picture that it prints."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from badweather.cli import main
from badweather.failures import CATALOGUE


def test_list_shows_every_failure(capsys):
    assert main(["list"]) == 0
    printed = capsys.readouterr().out
    assert all(f"  {id} " in printed for id in CATALOGUE)


def test_list_explains_one(capsys):
    main(["list", "stall"])
    printed = capsys.readouterr().out
    assert "What a good client does:" in printed
    assert "https://" in printed


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["serve", "cut"], "Do you mean cut-stream?"),
        (["run", "--only", "nonsense", "--", "x"], "there is no failure 'nonsense'"),
        (["run", "--ignore", "(", "--", "x"], "is no regular expression"),
        (["run"], "required"),
    ],
)
def test_wrong_arguments_are_explained(arguments, message, capsys):
    with pytest.raises(SystemExit) as end:
        main(arguments)
    assert end.value.code == 2
    assert message in capsys.readouterr().err


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["run", "--", "no-such-program"], "no program called 'no-such-program'"),
        (["run", "--recording", "no-such-file", "--", "x"], "There is no"),
        (["record", "--", sys.executable, "-c", "pass"], "Nothing was recorded"),
        (["serve", "--port", "99999"], "Port 99999 cannot be used"),
    ],
)
def test_other_problems_are_one_clear_sentence(arguments, message, capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(arguments) == 2
    assert message in capsys.readouterr().err


def test_run_reports_and_says_how_to_see_more(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    shutil.copy(Path(__file__).with_name("program.py"), "my agent.py")
    command = [sys.executable, "my agent.py", "careless"]
    assert main(["run", "--only", "cut-stream", "--", *command]) == 1
    printed = capsys.readouterr().out
    assert "1 failure went wrong without a word: cut-stream" in printed
    again = r"--only cut-stream --at 1 --show -- .+ [\"']my agent.py[\"'] careless"
    assert re.search(again, printed)


def test_serve_prints_the_addresses_and_answers():
    command = [sys.executable, "-m", "badweather.cli", "serve", "bad-key", "--port", "0"]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
    try:
        lines = [process.stdout.readline() for _ in range(5)]
    finally:
        process.kill()
        process.wait()
    assert lines[0].startswith("bad-key: HTTP 401")
    assert any("OPENAI_BASE_URL" in line and "http://127.0.0.1:" in line for line in lines)
