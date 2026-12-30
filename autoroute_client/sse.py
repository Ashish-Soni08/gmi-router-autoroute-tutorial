"""Server-sent events (SSE) parsing for streaming autoroute responses.

Implements just enough of the SSE wire rules: events are separated by blank
lines, an event's ``data:`` fields are joined with newlines, comment lines
(starting with ``:``) are ignored, and at most one optional space after the
colon is stripped. Payloads are decoded as UTF-8 regardless of the response's
declared charset.
"""

from __future__ import annotations

from collections.abc import Iterator

import requests


def iter_sse_data(response: requests.Response) -> Iterator[str]:
    """Yield the joined data payload of every SSE event in the response."""
    data_lines: list[str] = []
    for raw_line in response.iter_lines():
        line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else raw_line
        if line == "":
            if data_lines:
                yield "\n".join(data_lines)
                data_lines = []
            continue
        if line.startswith(":"):
            continue  # comment / keep-alive
        if line.startswith("data:"):
            value = line[len("data:") :]
            if value.startswith(" "):
                value = value[1:]
            data_lines.append(value)
    if data_lines:  # flush a trailing event not terminated by a blank line
        yield "\n".join(data_lines)
