"""In-process mock of the GMI Router /autoroute endpoint for offline tests.

Speaks just enough of the real contract to exercise the client: JSON
responses for stream=false, SSE streams of OpenAI-style chunks followed by a
routing_metadata event and [DONE], SSE error events, and plain HTTP errors.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast

STREAM_METADATA: dict[str, Any] = {
    "selected_model": "mock/small-model",
    "task_type": "chat",
    "selected_mode": "balanced",
    "fallback_models": ["mock/backup-model"],
    "recommendation_id": "rec-test-123",
}

# What the metadata looks like when the router fell back to its backup model
# before the first token.
FALLBACK_METADATA: dict[str, Any] = {**STREAM_METADATA, "selected_model": "mock/backup-model"}


def _sse(payload: str) -> bytes:
    return f"data: {payload}\n\n".encode()


class MockRouterServer(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.scenario = "json"
        self.recorded: list[dict[str, Any]] = []


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        server = cast(MockRouterServer, self.server)
        length = int(self.headers.get("Content-Length") or 0)
        body: dict[str, Any] = json.loads(self.rfile.read(length).decode() or "{}")
        server.recorded.append(body)

        if server.scenario == "json":
            self._send_json(
                {
                    "model": "mock/small-model",
                    "message": {"role": "assistant", "content": "mock response"},
                    "routing_metadata": STREAM_METADATA,
                }
            )
        elif server.scenario == "http_error":
            self._send_json({"error": "model generation failed"}, status=500)
        elif server.scenario == "stream":
            self._send_stream(["Hello, ", "world!"], STREAM_METADATA)
        elif server.scenario == "stream_with_junk":
            self._send_stream(["Hello, ", "world!"], STREAM_METADATA, junk=True)
        elif server.scenario == "stream_fallback":
            self._send_stream(["backup response"], FALLBACK_METADATA)
        elif server.scenario == "mid_stream_error":
            self._send_stream(["Hello, "], None, error={"message": "upstream model failed"})
        else:
            self._send_json({"error": f"unknown scenario {server.scenario!r}"}, status=500)

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("X-Recommendation-ID", "rec-test-123")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_stream(
        self,
        chunks: list[str],
        metadata: dict[str, Any] | None,
        error: dict[str, Any] | None = None,
        junk: bool = False,
    ) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("X-Recommendation-ID", "rec-test-123")
        self.end_headers()
        for chunk in chunks:
            if junk:
                # Non-JSON data lines (e.g. proxied keep-alives) must not break parsing.
                self.wfile.write(_sse("not-json"))
                junk = False
            self.wfile.write(_sse(json.dumps({"choices": [{"delta": {"content": chunk}}]})))
            self.wfile.flush()
        if error is not None:
            self.wfile.write(_sse(json.dumps({"error": error})))
        if metadata is not None:
            self.wfile.write(_sse(json.dumps({"routing_metadata": metadata})))
        self.wfile.write(_sse("[DONE]"))
        self.wfile.flush()

    def log_message(self, format: str, *args: Any) -> None:
        pass


class MockRouter:
    """Lifecycle wrapper around the mock server."""

    def __init__(self) -> None:
        self._server = MockRouterServer()
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        port = self._server.server_address[1]
        return f"http://127.0.0.1:{port}"

    @property
    def request_count(self) -> int:
        return len(self._server.recorded)

    @property
    def scenario(self) -> str:
        return self._server.scenario

    @scenario.setter
    def scenario(self, value: str) -> None:
        self._server.scenario = value

    @property
    def last_request(self) -> dict[str, Any]:
        return self._server.recorded[-1]

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)
