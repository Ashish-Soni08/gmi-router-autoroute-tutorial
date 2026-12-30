"""In-process loopback mock of the GMI Router /autoroute endpoint for offline tests.

Exposes composable response builders (``json_response``, ``raw_response``,
``sse_response``, ``stream_frames``) so each test declares the exact wire
payload it is exercising right next to its assertions.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast

STREAM_METADATA: dict[str, Any] = {
    "selected_model": "mock/small-model",
    "task_type": "chat",
    "selected_mode": "balanced",
    "fallback_models": ["mock/backup-model"],
    "recommendation_id": "rec-test-123",
}

FALLBACK_METADATA: dict[str, Any] = {
    **STREAM_METADATA,
    "selected_model": "mock/backup-model",
}


@dataclass(frozen=True)
class RecordedRequest:
    """One HTTP POST captured by :class:`MockRouter`."""

    path: str
    headers: dict[str, str]
    body: dict[str, Any]


@dataclass(frozen=True)
class MockResponse:
    """One scripted HTTP response served by :class:`MockRouter`."""

    status: int = 200
    content_type: str = "application/json"
    chunks: tuple[bytes, ...] = ()
    headers: dict[str, str] = field(default_factory=dict)


def sse_frame(payload: str, *, event: str | None = None) -> bytes:
    """Encode a single SSE event block as UTF-8 bytes."""
    prefix = f"event: {event}\n" if event is not None else ""
    return f"{prefix}data: {payload}\n\n".encode()


def json_response(
    payload: Any,
    *,
    status: int = 200,
    headers: dict[str, str] | None = None,
    content_type: str = "application/json",
) -> MockResponse:
    return MockResponse(
        status=status,
        content_type=content_type,
        chunks=(json.dumps(payload).encode("utf-8"),),
        headers=dict(headers or {}),
    )


def raw_response(
    body: bytes,
    *,
    status: int = 200,
    content_type: str = "application/json",
    headers: dict[str, str] | None = None,
) -> MockResponse:
    return MockResponse(
        status=status,
        content_type=content_type,
        chunks=(body,),
        headers=dict(headers or {}),
    )


def sse_response(
    *frames: bytes,
    status: int = 200,
    headers: dict[str, str] | None = None,
    content_type: str = "text/event-stream",
) -> MockResponse:
    return MockResponse(
        status=status,
        content_type=content_type,
        chunks=tuple(frames),
        headers=dict(headers or {}),
    )


def stream_frames(
    chunks: Sequence[str],
    *,
    metadata: dict[str, Any] | None = STREAM_METADATA,
    error: Any = None,
    include_done: bool = True,
    post_done: dict[str, Any] | None = None,
    junk_before_first: bool = False,
    headers: dict[str, str] | None = None,
) -> MockResponse:
    """Build a standard OpenAI-style SSE response for streaming tests."""
    frames: list[bytes] = []
    for index, text in enumerate(chunks):
        if junk_before_first and index == 0:
            frames.append(sse_frame("not-json"))
        frames.append(sse_frame(json.dumps({"choices": [{"delta": {"content": text}}]})))
    if error is not None:
        frames.append(sse_frame(json.dumps({"error": error})))
    if metadata is not None:
        frames.append(sse_frame(json.dumps({"routing_metadata": metadata})))
    if include_done:
        frames.append(sse_frame("[DONE]"))
    if post_done is not None:
        frames.append(sse_frame(json.dumps(post_done)))
    return sse_response(*frames, headers=headers)


DEFAULT_JSON_RESPONSE = json_response(
    {
        "model": "mock/small-model",
        "message": {"role": "assistant", "content": "mock response"},
        "routing_metadata": STREAM_METADATA,
    },
    headers={"X-Recommendation-ID": "rec-test-123"},
)


class _MockServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.response: MockResponse = DEFAULT_JSON_RESPONSE
        self.recorded: list[RecordedRequest] = []


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        server = cast(_MockServer, self.server)
        length = int(self.headers.get("Content-Length") or 0)
        raw_body = self.rfile.read(length).decode("utf-8") if length else ""
        body: dict[str, Any] = json.loads(raw_body) if raw_body else {}
        server.recorded.append(
            RecordedRequest(
                path=self.path,
                headers=dict(self.headers.items()),
                body=body,
            )
        )

        resp = server.response
        self.send_response(resp.status)
        self.send_header("Content-Type", resp.content_type)
        for key, value in resp.headers.items():
            self.send_header(key, value)
        if resp.content_type != "text/event-stream":
            total_len = sum(len(chunk) for chunk in resp.chunks)
            self.send_header("Content-Length", str(total_len))
        self.end_headers()
        for chunk in resp.chunks:
            self.wfile.write(chunk)
            self.wfile.flush()

    def log_message(self, format: str, *args: Any) -> None:
        pass


class MockRouter:
    """Lifecycle wrapper around the loopback HTTP test server."""

    def __init__(self) -> None:
        self._server = _MockServer()
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        )

    @property
    def url(self) -> str:
        port = self._server.server_address[1]
        return f"http://127.0.0.1:{port}"

    @property
    def response(self) -> MockResponse:
        return self._server.response

    @response.setter
    def response(self, value: MockResponse) -> None:
        self._server.response = value

    @property
    def requests(self) -> list[RecordedRequest]:
        return self._server.recorded

    @property
    def last_request(self) -> RecordedRequest:
        return self._server.recorded[-1]

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)
