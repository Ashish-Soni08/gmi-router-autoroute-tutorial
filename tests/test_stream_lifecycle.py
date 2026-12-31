"""Stream lifecycle: HTTP responses and owned sessions are always closed,
transport/UTF-8 failures preserve partial content, and secrets are scrubbed."""

import traceback
from collections.abc import Iterator

import pytest
import requests

from autoroute_client import (
    AutorouteClient,
    AutorouteHTTPError,
    AutorouteProtocolError,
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
        fail_exc: requests.RequestException | None = None,
        content_exc: requests.RequestException | None = None,
    ) -> None:
        self.status_code = status_code
        self.headers: dict[str, str] = headers or {"Content-Type": "text/event-stream"}
        self.closed = False
        self._chunks = chunks
        self._fail_after = fail_after
        self._fail_exc = fail_exc
        self._content_exc = content_exc

    @property
    def content(self) -> bytes:
        if self._content_exc is not None:
            raise self._content_exc
        return b"".join(self._chunks)

    def iter_content(self, chunk_size: int = 4096) -> Iterator[bytes]:
        del chunk_size
        for index, chunk in enumerate(self._chunks):
            if self._fail_after is not None and index == self._fail_after:
                raise self._fail_exc or requests.ConnectionError("connection reset")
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


def _request_exc_with_secret(secret: str) -> requests.ConnectionError:
    prepared = requests.Request(
        "POST",
        "http://mock.invalid/autoroute",
        headers={"Authorization": f"Bearer {secret}"},
    ).prepare()
    return requests.ConnectionError(f"failed with header Bearer {secret}", request=prepared)


def _assert_no_secret_leak(exc: BaseException, formatted_tb: str, secret: str) -> None:
    assert secret not in str(exc)
    assert "***" in str(exc)
    assert exc.__cause__ is None
    assert secret not in formatted_tb


def test_transport_failure_on_post_is_normalized_and_scrubs_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "sk-live-do-not-leak"
    with AutorouteClient(api_key=secret, base_url="http://mock.invalid") as client:

        def failing_post(*args: object, **kwargs: object) -> None:
            raise _request_exc_with_secret(secret)

        monkeypatch.setattr(client.session, "post", failing_post)

        try:
            client.route(MESSAGES)
        except AutorouteTransportError as exc:
            _assert_no_secret_leak(exc, traceback.format_exc(), secret)
        else:
            pytest.fail("expected AutorouteTransportError from route()")

        try:
            list(client.stream(MESSAGES))
        except AutorouteTransportError as exc:
            _assert_no_secret_leak(exc, traceback.format_exc(), secret)
        else:
            pytest.fail("expected AutorouteTransportError from stream()")


def test_transport_failures_reading_bodies_and_streams_never_leak_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "sk-live-do-not-leak"

    # 1. route() reading response.content
    content_resp = CloseTrackingResponse(
        [],
        headers={"Content-Type": "application/json"},
        content_exc=_request_exc_with_secret(secret),
    )
    with AutorouteClient(api_key=secret, base_url="http://mock.invalid") as client:
        monkeypatch.setattr(client.session, "post", lambda *a, **kw: content_resp)
        try:
            client.route(MESSAGES)
        except AutorouteTransportError as exc:
            _assert_no_secret_leak(exc, traceback.format_exc(), secret)
        else:
            pytest.fail("expected AutorouteTransportError reading response.content")
    assert content_resp.closed

    # 2. _read_bounded_text() reading non-200 error body
    err_body_resp = CloseTrackingResponse(
        [b"partial"],
        status_code=502,
        headers={"Content-Type": "text/plain"},
        fail_after=0,
        fail_exc=_request_exc_with_secret(secret),
    )
    with AutorouteClient(api_key=secret, base_url="http://mock.invalid") as client:
        monkeypatch.setattr(client.session, "post", lambda *a, **kw: err_body_resp)
        try:
            client.route(MESSAGES)
        except AutorouteTransportError as exc:
            _assert_no_secret_leak(exc, traceback.format_exc(), secret)
        else:
            pytest.fail("expected AutorouteTransportError reading error body")
    assert err_body_resp.closed

    # 3. _iter_events() mid-stream transport failure
    stream_resp = CloseTrackingResponse(
        STREAM_CHUNKS,
        fail_after=1,
        fail_exc=_request_exc_with_secret(secret),
    )
    with AutorouteClient(api_key=secret, base_url="http://mock.invalid") as client:
        monkeypatch.setattr(client.session, "post", lambda *a, **kw: stream_resp)
        try:
            list(client.stream(MESSAGES))
        except AutorouteStreamError as exc:
            _assert_no_secret_leak(exc, traceback.format_exc(), secret)
            assert exc.partial_content == "Hello, "
        else:
            pytest.fail("expected AutorouteStreamError on mid-stream failure")
    assert stream_resp.closed


def test_server_echoed_api_key_is_scrubbed_in_http_protocol_and_stream_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "sk-live-do-not-leak"

    # 1. Non-200 HTTP error body and recommendation header echoing the key
    http_err_resp = CloseTrackingResponse(
        [f'{{"error": "invalid token {secret}"}}'.encode()],
        status_code=401,
        headers={
            "Content-Type": "application/json",
            "X-Recommendation-ID": f"rec-{secret}",
        },
    )
    with AutorouteClient(api_key=secret, base_url="http://mock.invalid") as client:
        monkeypatch.setattr(client.session, "post", lambda *a, **kw: http_err_resp)
        try:
            client.route(MESSAGES)
        except AutorouteHTTPError as exc:
            _assert_no_secret_leak(exc, traceback.format_exc(), secret)
            assert secret not in exc.body
            assert secret not in exc.recommendation_id
        else:
            pytest.fail("expected AutorouteHTTPError on HTTP 401")

    # 2. HTTP 200 JSON error envelope on route()
    route_proto_resp = CloseTrackingResponse(
        [f'{{"error": {{"message": "rejected {secret}"}}}}'.encode()],
        headers={"Content-Type": "application/json"},
    )
    with AutorouteClient(api_key=secret, base_url="http://mock.invalid") as client:
        monkeypatch.setattr(client.session, "post", lambda *a, **kw: route_proto_resp)
        try:
            client.route(MESSAGES)
        except AutorouteProtocolError as exc:
            _assert_no_secret_leak(exc, traceback.format_exc(), secret)
        else:
            pytest.fail("expected AutorouteProtocolError on 200 JSON error in route()")

    # 3. HTTP 200 application/json error envelope on stream()
    stream_proto_resp = CloseTrackingResponse(
        [f'{{"error": {{"message": "rejected {secret}"}}}}'.encode()],
        headers={"Content-Type": "application/json"},
    )
    with AutorouteClient(api_key=secret, base_url="http://mock.invalid") as client:
        monkeypatch.setattr(client.session, "post", lambda *a, **kw: stream_proto_resp)
        try:
            list(client.stream(MESSAGES))
        except AutorouteProtocolError as exc:
            _assert_no_secret_leak(exc, traceback.format_exc(), secret)
        else:
            pytest.fail("expected AutorouteProtocolError on 200 JSON error in stream()")

    # 4. SSE error frame echoing the key on stream()
    sse_err_resp = CloseTrackingResponse(
        [
            STREAM_CHUNKS[0],
            f'data: {{"error": "bad bearer {secret}"}}\n\n'.encode(),
        ],
    )
    with AutorouteClient(api_key=secret, base_url="http://mock.invalid") as client:
        monkeypatch.setattr(client.session, "post", lambda *a, **kw: sse_err_resp)
        try:
            list(client.stream(MESSAGES))
        except AutorouteStreamError as exc:
            _assert_no_secret_leak(exc, traceback.format_exc(), secret)
            assert exc.partial_content == "Hello, "
        else:
            pytest.fail("expected AutorouteStreamError on SSE error frame")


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
