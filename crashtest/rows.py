"""The lines of the table: which failure, how the client is used, and which answer it hits."""

from __future__ import annotations

from dataclasses import dataclass

from badweather.failures import CATALOGUE, Failure, Group


@dataclass(frozen=True)
class Row:
    id: str
    mode: str
    failure_id: str = ""  # if it is not the id of the row
    title: str = ""  # if it is not that of the failure
    at: int = 1

    @property
    def failure(self) -> Failure:
        return CATALOGUE[self.failure_id or self.id]

    @property
    def name(self) -> str:
        return self.title or self.failure.title

    @property
    def group(self) -> Group:
        return Group.TOOLS if self.mode.startswith("agent") else self.failure.group


ROWS = (
    Row("rate-limit", "plain"),
    Row("rate-limit-long", "plain"),
    Row("overloaded", "plain"),
    Row("down", "plain"),
    Row("bad-key", "plain"),
    Row("too-long", "plain"),
    Row("reset", "plain"),
    Row("html-page", "plain"),
    Row("html-page-stream", "stream", "html-page", "The same, when a stream was asked for"),
    Row("error-in-stream", "stream"),
    Row("cut-stream", "stream"),
    Row("reset-stream", "stream"),
    Row("stall", "stream"),
    Row("only-pings", "stream"),
    Row("length", "plain"),
    Row("filtered", "plain"),
    Row("empty", "plain"),
    Row("new-finish-reason", "plain"),
    Row("cut-tool-call", "agent-stream", "cut-stream", "The stream ends inside a tool call"),
    Row("length-tool-call", "agent", "length", "The token limit is inside a tool call"),
    Row("length-tool-stream", "agent-stream", "length", "The same with a streamed answer"),
    Row("bad-json", "agent"),
    Row("unknown-tool", "agent"),
    Row("missing-argument", "agent"),
    Row("tool-loop", "agent"),
    Row("outage-after-tool", "agent", "outage", "500, three times, after the tool ran", at=2),
    Row("empty-after-tool", "agent", "empty", "An empty answer after the tool ran", at=2),
    Row("crlf", "stream"),
    Row("comments", "stream"),
    Row("split-character", "stream"),
    Row("line-separator", "stream"),
    Row("extra-event", "stream"),
    Row("no-usage", "plain"),
)
