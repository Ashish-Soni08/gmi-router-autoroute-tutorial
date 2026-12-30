"""Unit tests for the chunk-based SSE event parser (zero HTTP dependency)."""

import pytest

from autoroute_client.sse import SSEEvent, iter_sse_events


def _collect(*chunks: bytes) -> list[SSEEvent]:
    return list(iter_sse_events(chunks))


def test_single_event() -> None:
    assert _collect(b'data: {"a": 1}\n\n') == [SSEEvent(data='{"a": 1}')]


def test_data_line_without_space() -> None:
    assert _collect(b'data:{"a": 1}\n\n') == [SSEEvent(data='{"a": 1}')]


def test_multiline_data_is_joined() -> None:
    assert _collect(b'data: {"a":\ndata: 1}\n\n') == [SSEEvent(data='{"a":\n1}')]


def test_only_one_leading_space_is_stripped() -> None:
    assert _collect(b"data:  two-spaces\n\n") == [SSEEvent(data=" two-spaces")]


def test_comment_lines_are_ignored() -> None:
    assert _collect(b": keep-alive\ndata: x\n\n") == [SSEEvent(data="x")]


def test_blank_line_separates_events() -> None:
    assert _collect(b"data: a\n\ndata: b\n\n") == [SSEEvent(data="a"), SSEEvent(data="b")]


def test_trailing_event_without_blank_line_is_flushed() -> None:
    assert _collect(b"data: a\n\ndata: b") == [SSEEvent(data="a"), SSEEvent(data="b")]


def test_utf8_payloads_decode() -> None:
    assert _collect("data: héllo 👋\n\n".encode()) == [SSEEvent(data="héllo 👋")]


def test_event_type_is_tracked_and_reset() -> None:
    payload = b"event: routing_metadata\ndata: {}\n\ndata: next\n\n"
    assert _collect(payload) == [
        SSEEvent(data="{}", event="routing_metadata"),
        SSEEvent(data="next", event="message"),
    ]


def test_crlf_split_across_chunk_boundary_does_not_split_event() -> None:
    """A \\r\\n straddling two chunks (such as a 512-byte boundary) must be
    treated as a single line ending, not as a blank line splitting the event."""
    first = b"data: " + b"a" * 505 + b"\r"
    second = b"\ndata: b\r\n\r\n"
    assert _collect(first, second) == [SSEEvent(data="a" * 505 + "\nb")]


def test_utf8_bom_at_stream_start_is_stripped() -> None:
    assert _collect(b"\xef", b"\xbb", b"\xbfdata: hi\n\n") == [SSEEvent(data="hi")]


def test_multibyte_utf8_split_across_chunks_decodes_cleanly() -> None:
    emoji = "👋".encode()  # 4 bytes
    assert _collect(b"data: " + emoji[:2], emoji[2:] + b"\n\n") == [SSEEvent(data="👋")]


def test_invalid_utf8_raises_unicode_decode_error() -> None:
    with pytest.raises(UnicodeDecodeError):
        _collect(b"data: \xff\xfe\n\n")
