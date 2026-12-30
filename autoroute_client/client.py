"""Client for the GMI Router /autoroute endpoint."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator, Sequence
from typing import Any

import requests

from .errors import AutorouteHTTPError, AutorouteStreamError
from .models import ContentDelta, MetadataEvent, RouteResponse, RoutingMetadata, StreamEvent
from .sse import iter_sse_data

DEFAULT_BASE_URL = "https://console.gmicloud.ai/api/v1/ie/recommendation"
VALID_MODES: tuple[str, ...] = ("cost", "balanced", "quality")
DEFAULT_TIMEOUT_SECONDS = 120.0

Message = dict[str, str]


class AutorouteClient:
    """Thin wrapper around POST {base_url}/autoroute.

    Reads the API key from the GMI_API_KEY environment variable unless one is
    passed explicitly. The endpoint is stateless: pass the full conversation
    in ``messages`` on every call.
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

    def route(self, messages: Sequence[Message], mode: str | None = None) -> RouteResponse:
        """Send a non-streaming autoroute request and return the full response."""
        response = self.session.post(
            f"{self.base_url}/autoroute",
            headers=self._headers(),
            json=self._payload(messages, mode, stream=False),
            timeout=self.timeout,
        )
        if response.status_code != 200:
            raise AutorouteHTTPError(response.status_code, response.text)
        data: dict[str, Any] = response.json()
        message = data.get("message") or {}
        return RouteResponse(
            model=str(data.get("model", "")),
            content=str(message.get("content", "")),
            routing_metadata=RoutingMetadata.from_dict(data.get("routing_metadata") or {}),
        )

    def stream(self, messages: Sequence[Message], mode: str | None = None) -> Iterator[StreamEvent]:
        """Stream an autoroute request.

        Yields ContentDelta events as tokens arrive, then a single
        MetadataEvent with the routing decision. Raises AutorouteStreamError
        if the endpoint emits an error event; the exception carries the
        partial content received before the failure.
        """
        response = self.session.post(
            f"{self.base_url}/autoroute",
            headers=self._headers(),
            json=self._payload(messages, mode, stream=True),
            timeout=self.timeout,
            stream=True,
        )
        if response.status_code != 200:
            raise AutorouteHTTPError(response.status_code, response.text)
        yield from self._iter_events(response)

    def _iter_events(self, response: requests.Response) -> Iterator[StreamEvent]:
        partial: list[str] = []
        for data in iter_sse_data(response):
            if data == "[DONE]":
                return
            try:
                event: dict[str, Any] = json.loads(data)
            except json.JSONDecodeError:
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
    choices = event.get("choices") or []
    if not choices:
        return ""
    delta = choices[0].get("delta") or {}
    return str(delta.get("content") or "")
