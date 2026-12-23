"""The lines of the table."""

from crashtest.cells import Row

ROWS = (
    Row("rate-limit", "rate-limit", "plain"),
    Row("error-in-stream", "error-in-stream", "stream"),
    Row("cut-stream", "cut-stream", "stream"),
    Row("length", "length", "plain"),
    Row("cut-tool-call", "cut-stream", "agent-stream"),
)
