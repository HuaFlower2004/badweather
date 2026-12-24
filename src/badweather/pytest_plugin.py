"""The fixture `bad_weather` for your own tests."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest

from badweather.failures import CATALOGUE
from badweather.process import addresses
from badweather.server import Server


@pytest.fixture
def bad_weather(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Server]]:
    """Start the API with a failure, and point the SDKs at it.

    def test_a_cut_stream_is_an_error(bad_weather):
        bad_weather("cut-stream")
        with pytest.raises(MyError):
            ask("Can I delete the backup?")
    """
    running: list[Server] = []

    def start(failure: str | None = None, **options: Any) -> Server:
        server = Server(CATALOGUE[failure] if failure else None, **options).__enter__()
        running.append(server)
        for name, value in addresses(server).items():
            monkeypatch.setenv(name, value)
        for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
            monkeypatch.setenv(name, "sk-badweather")
        return server

    yield start
    for server in running:
        server.__exit__()
