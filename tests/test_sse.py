"""Unit tests for the SSE event accumulator (no HTTP server involved)."""

from collections.abc import Iterator

from autoroute_client.sse import iter_sse_data


class FakeResponse:
    """Minimal stand-in for requests.Response (iter_lines over byte lines)."""

    def __init__(self, body: bytes) -> None:
        self._body = body

    def iter_lines(self) -> Iterator[bytes]:
        yield from self._body.splitlines()


def _collect(body: bytes) -> list[str]:
    return list(iter_sse_data(FakeResponse(body)))  # type: ignore[arg-type]


def test_single_event() -> None:
    assert _collect(b'data: {"a": 1}\n\n') == ['{"a": 1}']


def test_data_line_without_space() -> None:
    assert _collect(b'data:{"a": 1}\n\n') == ['{"a": 1}']


def test_multiline_data_is_joined() -> None:
    assert _collect(b'data: {"a":\ndata: 1}\n\n') == ['{"a":\n1}']


def test_only_one_leading_space_is_stripped() -> None:
    assert _collect(b"data:  two-spaces\n\n") == [" two-spaces"]


def test_comment_lines_are_ignored() -> None:
    assert _collect(b": keep-alive\ndata: x\n\n") == ["x"]


def test_blank_line_separates_events() -> None:
    assert _collect(b"data: a\n\ndata: b\n\n") == ["a", "b"]


def test_trailing_event_without_blank_line_is_flushed() -> None:
    assert _collect(b"data: a\n\ndata: b") == ["a", "b"]


def test_utf8_payloads_decode() -> None:
    assert _collect("data: héllo 👋\n\n".encode()) == ["héllo 👋"]
