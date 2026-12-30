"""Server-sent events (SSE) parser for streaming autoroute responses.

Operates on raw byte chunks with zero HTTP-client coupling: incrementally
decodes UTF-8 across arbitrary chunk boundaries, strips an optional leading
UTF-8 BOM, handles ``\\r\\n``, ``\\n``, and ``\\r`` line endings even when
``\\r\\n`` straddles a chunk boundary, tracks ``event:`` types, joins
multi-line ``data:`` fields with ``\\n``, ignores comment lines, and strips at
most one leading space after the colon.
"""

from __future__ import annotations

import codecs
from collections.abc import Iterable, Iterator
from dataclasses import dataclass


@dataclass(frozen=True)
class SSEEvent:
    """One dispatched Server-Sent Event."""

    data: str
    event: str = "message"


def _drain_lines(buf: str, *, eof: bool) -> tuple[list[str], str]:
    """Split complete SSE lines from ``buf``, holding a trailing ``\\r`` until next chunk."""
    lines: list[str] = []
    i = 0
    n = len(buf)
    start = 0
    while i < n:
        ch = buf[i]
        if ch == "\n":
            lines.append(buf[start:i])
            i += 1
            start = i
        elif ch == "\r":
            if i + 1 == n and not eof:
                break
            lines.append(buf[start:i])
            if i + 1 < n and buf[i + 1] == "\n":
                i += 2
            else:
                i += 1
            start = i
        else:
            i += 1
    rem = buf[start:]
    if eof and rem:
        lines.append(rem)
        rem = ""
    return lines, rem


def iter_sse_events(chunks: Iterable[bytes]) -> Iterator[SSEEvent]:
    """Yield :class:`SSEEvent` objects parsed from an iterable of raw UTF-8 byte chunks."""
    decoder = codecs.getincrementaldecoder("utf-8")("strict")
    buf = ""
    bom_checked = False
    event_type = "message"
    data_lines: list[str] = []

    def process_lines(lines: list[str]) -> Iterator[SSEEvent]:
        nonlocal event_type, data_lines
        for line in lines:
            if line == "":
                if data_lines:
                    yield SSEEvent(data="\n".join(data_lines), event=event_type)
                    data_lines = []
                event_type = "message"
                continue
            if line.startswith(":"):
                continue
            field, sep, value = line.partition(":")
            if sep:
                value = value.removeprefix(" ")
            if field == "data":
                data_lines.append(value)
            elif field == "event":
                event_type = value or "message"

    for chunk in chunks:
        if not chunk:
            continue
        text = decoder.decode(chunk, final=False)
        if not text:
            continue
        if not bom_checked:
            text = text.removeprefix("\ufeff")
            bom_checked = True
        buf += text
        lines, buf = _drain_lines(buf, eof=False)
        yield from process_lines(lines)

    tail = decoder.decode(b"", final=True)
    if tail:
        if not bom_checked:
            tail = tail.removeprefix("\ufeff")
            bom_checked = True
        buf += tail
    lines, buf = _drain_lines(buf, eof=True)
    yield from process_lines(lines)

    if data_lines:
        yield SSEEvent(data="\n".join(data_lines), event=event_type)
