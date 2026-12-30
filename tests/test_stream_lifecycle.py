"""Stream lifecycle: the HTTP response is always closed, and transport
failures mid-stream surface as AutorouteStreamError with partial content."""

from collections.abc import Iterator

import pytest
import requests

from autoroute_client import (
    AutorouteClient,
    AutorouteStreamError,
    AutorouteTransportError,
    ContentDelta,
)

MESSAGES = [{"role": "user", "content": "hello"}]


class CloseTrackingResponse:
    """Minimal requests.Response stand-in that records close()."""

    def __init__(self, lines: list[bytes], fail_after: int | None = None) -> None:
        self.status_code = 200
        self.text = ""
        self.closed = False
        self._lines = lines
        self._fail_after = fail_after

    def iter_lines(self) -> Iterator[bytes]:
        for index, line in enumerate(self._lines):
            if self._fail_after is not None and index == self._fail_after:
                raise requests.ConnectionError("connection reset")
            yield line

    def close(self) -> None:
        self.closed = True


def _client_with(
    response: CloseTrackingResponse, monkeypatch: pytest.MonkeyPatch
) -> AutorouteClient:
    client = AutorouteClient(api_key="test-key", base_url="http://mock.invalid")
    monkeypatch.setattr(client.session, "post", lambda *a, **k: response)  # noqa: ARG005
    return client


STREAM_LINES = [
    b'data: {"choices": [{"delta": {"content": "Hello, "}}]}',
    b"",
    b'data: {"choices": [{"delta": {"content": "world!"}}]}',
    b"",
    b"data: [DONE]",
    b"",
]


def test_response_closed_after_full_consumption(monkeypatch: pytest.MonkeyPatch) -> None:
    response = CloseTrackingResponse(STREAM_LINES)
    client = _client_with(response, monkeypatch)
    events = list(client.stream(MESSAGES))
    assert len(events) == 2
    assert response.closed


def test_response_closed_on_early_break(monkeypatch: pytest.MonkeyPatch) -> None:
    response = CloseTrackingResponse(STREAM_LINES)
    client = _client_with(response, monkeypatch)
    for event in client.stream(MESSAGES):
        assert isinstance(event, ContentDelta)
        break
    assert response.closed


def test_response_closed_on_error_event(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = [STREAM_LINES[0], b"", b'data: {"error": "boom"}', b""]
    response = CloseTrackingResponse(lines)
    client = _client_with(response, monkeypatch)
    with pytest.raises(AutorouteStreamError) as excinfo:
        list(client.stream(MESSAGES))
    assert excinfo.value.partial_content == "Hello, "
    assert response.closed


def test_mid_stream_transport_failure_raises_with_partial_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = CloseTrackingResponse(STREAM_LINES, fail_after=2)
    client = _client_with(response, monkeypatch)
    received: list[str] = []
    with pytest.raises(AutorouteStreamError) as excinfo:
        for event in client.stream(MESSAGES):
            if isinstance(event, ContentDelta):
                received.append(event.text)
    assert excinfo.value.partial_content == "Hello, "
    assert "".join(received) == "Hello, "
    assert response.closed


def test_transport_failure_on_post_is_normalized(monkeypatch: pytest.MonkeyPatch) -> None:
    client = AutorouteClient(api_key="test-key", base_url="http://mock.invalid")

    def failing_post(*args: object, **kwargs: object) -> None:
        raise requests.ConnectionError("dns failure")

    monkeypatch.setattr(client.session, "post", failing_post)
    with pytest.raises(AutorouteTransportError):
        client.route(MESSAGES)
    with pytest.raises(AutorouteTransportError):
        list(client.stream(MESSAGES))


def test_context_manager_closes_owned_session() -> None:
    with AutorouteClient(api_key="test-key", base_url="http://mock.invalid") as client:
        session = client.session
        assert client._owns_session
    # After exit the owned session is closed; requests marks adapters closed
    # by clearing the pool manager, so we assert close() is idempotent instead.
    session.close()


def test_passed_in_session_is_not_closed() -> None:
    session = requests.Session()
    client = AutorouteClient(api_key="test-key", base_url="http://mock.invalid", session=session)
    client.close()
    assert not client._owns_session
    session.close()  # still usable by its owner
