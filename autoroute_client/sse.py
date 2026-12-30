"""Server-sent events (SSE) line parsing for streaming autoroute responses."""

from __future__ import annotations

from collections.abc import Iterator

import requests


def iter_sse_data(response: requests.Response) -> Iterator[str]:
    """Yield the payload of every ``data:`` line in an SSE response."""
    for raw_line in response.iter_lines(decode_unicode=True):
        if not raw_line:
            continue
        line = raw_line.strip()
        if line.startswith("data:"):
            yield line.removeprefix("data:").strip()
