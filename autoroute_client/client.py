"""Client for the GMI Router /autoroute endpoint."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator, Sequence
from types import TracebackType
from typing import Any

import requests

from .errors import (
    AutorouteHTTPError,
    AutorouteProtocolError,
    AutorouteStreamError,
    AutorouteTransportError,
)
from .models import ContentDelta, MetadataEvent, RouteResponse, RoutingMetadata, StreamEvent
from .sse import iter_sse_data

DEFAULT_BASE_URL = "https://console.gmicloud.ai/api/v1/ie/recommendation"
VALID_MODES: tuple[str, ...] = ("cost", "balanced", "quality")
DEFAULT_TIMEOUT_SECONDS = 120.0

Message = dict[str, str]


class AutorouteClient:
    """Thin wrapper around POST {base_url}/autoroute.

    Reads the API key from the GMI_API_KEY environment variable unless one is
    passed explicitly. The GMI Router docs describe the endpoint as stateless:
    pass the full conversation in ``messages`` on every call.

    The client owns its ``requests.Session`` unless one is passed in. Use it
    as a context manager (or call :meth:`close`) to release connections.
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        session: requests.Session | None = None,
    ) -> None:
        self.api_key = api_key or os.environ.get("GMI_API_KEY", "")
        if not self.api_key:
            raise ValueError("pass api_key= or set the GMI_API_KEY environment variable")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()
        self._owns_session = session is None

    def __enter__(self) -> AutorouteClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying session if this client created it."""
        if self._owns_session:
            self.session.close()

    def route(self, messages: Sequence[Message], mode: str | None = None) -> RouteResponse:
        """Send a non-streaming autoroute request and return the full response."""
        response = self._post(messages, mode, stream=False)
        try:
            try:
                data: Any = response.json()
            except ValueError as exc:
                raise AutorouteProtocolError(
                    f"autoroute response was not valid JSON: {exc}"
                ) from exc
            if not isinstance(data, dict):
                raise AutorouteProtocolError(
                    f"expected a JSON object response, got {type(data).__name__}"
                )
            message = data.get("message") or {}
            if not isinstance(message, dict):
                raise AutorouteProtocolError(
                    f"expected 'message' to be an object, got {type(message).__name__}"
                )
            content = message.get("content")
            if content is not None and not isinstance(content, str):
                raise AutorouteProtocolError(
                    f"expected 'message.content' to be a string, got {type(content).__name__}"
                )
            model = data.get("model")
            if model is not None and not isinstance(model, str):
                raise AutorouteProtocolError(
                    f"expected 'model' to be a string, got {type(model).__name__}"
                )
            return RouteResponse(
                model=model or "",
                content=content or "",
                routing_metadata=RoutingMetadata.from_dict(data.get("routing_metadata") or {}),
            )
        finally:
            response.close()

    def stream(self, messages: Sequence[Message], mode: str | None = None) -> Iterator[StreamEvent]:
        """Stream an autoroute request.

        Yields ContentDelta events as tokens arrive and MetadataEvent events
        carrying routing metadata. Raises AutorouteStreamError if the stream
        emits an error event or fails mid-stream; the exception carries the
        partial content received before the failure. The HTTP response is
        closed when the generator finishes, fails, or is closed early.
        """
        response = self._post(messages, mode, stream=True)
        try:
            yield from self._iter_events(response)
        finally:
            response.close()

    def _post(
        self, messages: Sequence[Message], mode: str | None, *, stream: bool
    ) -> requests.Response:
        try:
            response = self.session.post(
                f"{self.base_url}/autoroute",
                headers=self._headers(),
                json=self._payload(messages, mode, stream=stream),
                timeout=self.timeout,
                stream=stream,
            )
        except requests.RequestException as exc:
            raise AutorouteTransportError(f"autoroute request failed: {exc}") from exc
        if response.status_code != 200:
            body = response.text
            response.close()
            raise AutorouteHTTPError(response.status_code, body)
        return response

    def _iter_events(self, response: requests.Response) -> Iterator[StreamEvent]:
        partial: list[str] = []
        try:
            for data in iter_sse_data(response):
                if data == "[DONE]":
                    return
                try:
                    event: Any = json.loads(data)
                except json.JSONDecodeError:
                    continue  # tolerate non-JSON data (e.g. proxied keep-alives)
                if not isinstance(event, dict):
                    continue
                if "routing_metadata" in event:
                    yield MetadataEvent(RoutingMetadata.from_dict(event["routing_metadata"]))
                elif "error" in event:
                    raise AutorouteStreamError(str(event["error"]), "".join(partial))
                else:
                    text = _extract_delta(event)
                    if text:
                        partial.append(text)
                        yield ContentDelta(text)
        except requests.RequestException as exc:
            raise AutorouteStreamError(f"stream failed: {exc}", "".join(partial)) from exc

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    @staticmethod
    def _payload(messages: Sequence[Message], mode: str | None, *, stream: bool) -> dict[str, Any]:
        if mode is not None and mode not in VALID_MODES:
            raise ValueError(f"mode must be one of {VALID_MODES}, got {mode!r}")
        payload: dict[str, Any] = {"messages": list(messages), "stream": stream}
        if mode is not None:
            payload["mode"] = mode
        return payload


def _extract_delta(event: dict[str, Any]) -> str:
    """Pull assistant text out of an OpenAI-style streamed chunk."""
    choices = event.get("choices")
    if choices is None:
        return ""
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0]
    if not isinstance(first, dict):
        raise AutorouteProtocolError(
            f"expected 'choices[0]' to be an object, got {type(first).__name__}"
        )
    delta = first.get("delta") or {}
    if not isinstance(delta, dict):
        raise AutorouteProtocolError(
            f"expected 'choices[0].delta' to be an object, got {type(delta).__name__}"
        )
    content = delta.get("content")
    if content is None:
        return ""
    if not isinstance(content, str):
        raise AutorouteProtocolError(
            f"expected 'delta.content' to be a string, got {type(content).__name__}"
        )
    return content
