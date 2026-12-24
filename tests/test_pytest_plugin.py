from __future__ import annotations

import os

from conftest import ask


def test_the_fixture_points_the_sdks_at_the_failure(bad_weather):
    server = bad_weather("bad-key")
    assert os.environ["OPENAI_BASE_URL"] == server.openai_url
    assert os.environ["OPENAI_API_KEY"] == "sk-badweather"
    assert ask(server, "chat").status == 401
