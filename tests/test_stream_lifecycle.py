"""Stream lifecycle: HTTP responses and owned sessions are always closed,
transport/UTF-8 failures preserve partial content, and secrets are scrubbed."""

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
    """Minimal requests.Response stand-in that tracks close() calls."""

    def __init__(
        self,
        chunks: list[bytes],
        *,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        fail_after: int | None = None,
    ) -> None:
        self.status_code = status_code
        self.headers: dict[str, str] = headers or {"Content-Type": "text/event-stream"}
        self.closed = False
        self._chunks = chunks
        self._fail_after = fail_after

    def iter_content(self, chunk_size: int = 4096) -> Iterator[bytes]:
        del chunk_size
        for index, chunk in enumerate(self._chunks):
            if self._fail_after is not None and index == self._fail_after:
                raise requests.ConnectionError("connection reset")
            yield chunk

    def close(self) -> None:
        self.closed = True


def _client_with(
    response: CloseTrackingResponse, monkeypatch: pytest.MonkeyPatch
) -> AutorouteClient:
    client = AutorouteClient(api_key="test-key", base_url="http://mock.invalid")
    monkeypatch.setattr(client.session, "post", lambda *args, **kwargs: response)
    return client


STREAM_CHUNKS = [
    b'data: {"choices": [{"delta": {"content": "Hello, "}}]}\n\n',
    b'data: {"choices": [{"delta": {"content": "world!"}}]}\n\n',
    b"data: [DONE]\n\n",
]


def test_response_closed_after_full_consumption(monkeypatch: pytest.MonkeyPatch) -> None:
    response = CloseTrackingResponse(STREAM_CHUNKS)
    with _client_with(response, monkeypatch) as client:
        events = list(client.stream(MESSAGES))
    assert len(events) == 2
    assert response.closed


def test_response_closed_on_early_break(monkeypatch: pytest.MonkeyPatch) -> None:
    response = CloseTrackingResponse(STREAM_CHUNKS)
    with _client_with(response, monkeypatch) as client:
        for event in client.stream(MESSAGES):
            assert isinstance(event, ContentDelta)
            break
    assert response.closed


def test_response_closed_on_error_event(monkeypatch: pytest.MonkeyPatch) -> None:
    chunks = [STREAM_CHUNKS[0], b'data: {"error": "boom"}\n\n']
    response = CloseTrackingResponse(chunks)
    with (
        _client_with(response, monkeypatch) as client,
        pytest.raises(AutorouteStreamError) as excinfo,
    ):
        list(client.stream(MESSAGES))
    assert excinfo.value.partial_content == "Hello, "
    assert response.closed


def test_mid_stream_transport_failure_raises_with_partial_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = CloseTrackingResponse(STREAM_CHUNKS, fail_after=1)
    received: list[str] = []
    with (
        _client_with(response, monkeypatch) as client,
        pytest.raises(AutorouteStreamError) as excinfo,
    ):
        for event in client.stream(MESSAGES):
            if isinstance(event, ContentDelta):
                received.append(event.text)
    assert excinfo.value.partial_content == "Hello, "
    assert "".join(received) == "Hello, "
    assert response.closed


def test_mid_stream_invalid_utf8_raises_stream_error_with_partial_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = CloseTrackingResponse([STREAM_CHUNKS[0], b"data: \xff\xfe\n\n"])
    with (
        _client_with(response, monkeypatch) as client,
        pytest.raises(AutorouteStreamError, match="UTF-8") as excinfo,
    ):
        list(client.stream(MESSAGES))
    assert excinfo.value.partial_content == "Hello, "
    assert response.closed


def test_non_200_error_body_transport_failure_closes_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = CloseTrackingResponse([b"partial"], status_code=502, fail_after=0)
    with _client_with(response, monkeypatch) as client, pytest.raises(AutorouteTransportError):
        list(client.stream(MESSAGES))
    assert response.closed


def test_transport_failure_on_post_is_normalized_and_scrubs_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "sk-live-do-not-leak"
    with AutorouteClient(api_key=secret, base_url="http://mock.invalid") as client:

        def failing_post(*args: object, **kwargs: object) -> None:
            raise requests.ConnectionError(f"failed with header Bearer {secret}")

        monkeypatch.setattr(client.session, "post", failing_post)
        with pytest.raises(AutorouteTransportError) as route_exc:
            client.route(MESSAGES)
        assert secret not in str(route_exc.value)
        assert "***" in str(route_exc.value)

        with pytest.raises(AutorouteTransportError) as stream_exc:
            list(client.stream(MESSAGES))
        assert secret not in str(stream_exc.value)


def test_context_manager_actually_closes_owned_session(monkeypatch: pytest.MonkeyPatch) -> None:
    close_calls = 0
    with AutorouteClient(api_key="test-key", base_url="http://mock.invalid") as client:
        original_close = client.session.close

        def tracked_close() -> None:
            nonlocal close_calls
            close_calls += 1
            original_close()

        monkeypatch.setattr(client.session, "close", tracked_close)
    assert close_calls == 1


def test_passed_in_session_is_not_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    session = requests.Session()
    close_calls = 0
    original_close = session.close

    def tracked_close() -> None:
        nonlocal close_calls
        close_calls += 1
        original_close()

    monkeypatch.setattr(session, "close", tracked_close)
    with AutorouteClient(
        api_key="test-key", base_url="http://mock.invalid", session=session
    ) as client:
        assert not client._owns_session
    assert close_calls == 0
    original_close()
