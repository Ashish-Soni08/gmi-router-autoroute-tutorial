"""Client for the GMI Router /autoroute endpoint."""

from __future__ import annotations

import json
import math
import os
from collections.abc import Iterator, Mapping, Sequence
from types import TracebackType
from typing import Any
from urllib.parse import urlsplit

import requests

from .errors import (
    AutorouteHTTPError,
    AutorouteProtocolError,
    AutorouteStreamError,
    AutorouteTransportError,
)
from .models import (
    VALID_MODES,
    ContentDelta,
    Message,
    MetadataEvent,
    RouteResponse,
    RoutingMode,
    StreamEvent,
    extract_error_message,
    parse_stream_frame,
)
from .sse import iter_sse_events

DEFAULT_BASE_URL = "https://console.gmicloud.ai/api/v1/ie/recommendation"
DEFAULT_TIMEOUT_SECONDS = 120.0
MAX_ERROR_BODY_BYTES = 65_536

Timeout = float | tuple[float, float]


def _is_printable_ascii_token(value: str) -> bool:
    return bool(value) and all(0x21 <= ord(ch) <= 0x7E for ch in value)


def _validate_header_token(value: str, name: str) -> str:
    if not isinstance(value, str) or not _is_printable_ascii_token(value):
        raise ValueError(
            f"{name} must be a non-empty printable ASCII string "
            "without whitespace or control characters"
        )
    return value


def _validate_base_url(base_url: str) -> str:
    if not isinstance(base_url, str) or not _is_printable_ascii_token(base_url):
        raise ValueError("base_url must be a valid http:// or https:// URL")
    parsed = urlsplit(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("base_url must use http:// or https:// with a valid host")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("base_url must not contain embedded credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("base_url must not contain a query string or fragment")
    return base_url.rstrip("/")


def _validate_positive_finite(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a positive finite number")
    result = float(value)
    if not math.isfinite(result) or result <= 0:
        raise ValueError(f"{name} must be a positive finite number")
    return result


def _validate_timeout(timeout: Timeout) -> Timeout:
    if isinstance(timeout, tuple):
        if len(timeout) != 2:
            raise ValueError("timeout tuple must have exactly two elements: (connect, read)")
        return (
            _validate_positive_finite(timeout[0], "connect timeout"),
            _validate_positive_finite(timeout[1], "read timeout"),
        )
    return _validate_positive_finite(timeout, "timeout")


MessageInput = Message | Mapping[str, str]


def _validate_messages(messages: Sequence[MessageInput]) -> list[dict[str, Any]]:
    if isinstance(messages, (str, bytes)) or not isinstance(messages, Sequence) or not messages:
        raise ValueError("messages must be a non-empty sequence of message mappings")
    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(messages):
        if not isinstance(item, Mapping):
            raise ValueError(f"messages[{index}] must be a mapping with 'role' and 'content'")
        role = item.get("role")
        content = item.get("content")
        if not isinstance(role, str) or not role.strip():
            raise ValueError(f"messages[{index}]['role'] must be a non-empty string")
        if not isinstance(content, str):
            raise ValueError(f"messages[{index}]['content'] must be a string")
        normalized.append(dict(item))
    return normalized


class AutorouteClient:
    """Thin wrapper around ``POST {base_url}/autoroute``.

    Reads the API key from the ``GMI_API_KEY`` environment variable unless one
    is passed explicitly. The endpoint is stateless: pass the full conversation
    in ``messages`` on every call.

    The client owns its ``requests.Session`` unless one is passed in. Use it as
    a context manager (or call :meth:`close`) to release connections.
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: Timeout = DEFAULT_TIMEOUT_SECONDS,
        organization_id: str | None = None,
        session: requests.Session | None = None,
    ) -> None:
        if api_key is None:
            raw_key = os.environ.get("GMI_API_KEY", "")
            if not raw_key:
                raise ValueError("pass api_key= or set the GMI_API_KEY environment variable")
        else:
            raw_key = api_key
            if not raw_key:
                raise ValueError("api_key must be a non-empty string")
        self._api_key = _validate_header_token(raw_key, "api_key")
        self._organization_id = (
            None
            if organization_id is None
            else _validate_header_token(organization_id, "organization_id")
        )
        self.base_url = _validate_base_url(base_url)
        self.timeout = _validate_timeout(timeout)
        self.session = requests.Session() if session is None else session
        self._owns_session = session is None

    def __repr__(self) -> str:
        return f"AutorouteClient(base_url={self.base_url!r}, api_key='***')"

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

    def route(
        self,
        messages: Sequence[MessageInput],
        mode: RoutingMode | str | None = None,
    ) -> RouteResponse:
        """Send a non-streaming autoroute request and return the full response."""
        payload = self._payload(messages, mode, stream=False)
        response = self._post(payload, stream=False)
        try:
            try:
                raw_bytes = response.content
            except requests.RequestException as exc:
                raise AutorouteTransportError(
                    f"autoroute response read failed ({type(exc).__name__}): "
                    f"{self._scrub_secret(str(exc))}"
                ) from None
            try:
                data: Any = json.loads(raw_bytes.decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as exc:
                raise AutorouteProtocolError(
                    f"autoroute response was not valid JSON: {self._scrub_secret(str(exc))}"
                ) from None
            try:
                return RouteResponse.from_dict(
                    data,
                    header_recommendation_id=response.headers.get("X-Recommendation-ID", ""),
                )
            except AutorouteProtocolError as exc:
                raise AutorouteProtocolError(self._scrub_secret(str(exc))) from None
        finally:
            response.close()

    def stream(
        self,
        messages: Sequence[MessageInput],
        mode: RoutingMode | str | None = None,
    ) -> Iterator[StreamEvent]:
        """Stream an autoroute request.

        Validates inputs eagerly at call time, then yields :class:`ContentDelta`
        events as tokens arrive and :class:`MetadataEvent` events carrying
        routing metadata. Raises :class:`AutorouteStreamError` if the stream
        emits an error event, fails at the transport level mid-stream, contains
        invalid UTF-8, or ends before ``[DONE]``; the exception carries the
        partial content received before the failure.
        """
        payload = self._payload(messages, mode, stream=True)
        return self._stream_events(payload)

    def _stream_events(self, payload: dict[str, Any]) -> Iterator[StreamEvent]:
        response = self._post(payload, stream=True)
        try:
            content_type = response.headers.get("Content-Type", "").lower()
            if "application/json" in content_type:
                body = self._read_bounded_text(response)
                try:
                    parsed: Any = json.loads(body)
                except ValueError:
                    raise AutorouteProtocolError(
                        "expected text/event-stream for streaming request, got application/json"
                    ) from None
                if isinstance(parsed, dict) and parsed.get("error"):
                    err_text = self._scrub_secret(extract_error_message(parsed["error"]))
                    raise AutorouteProtocolError(
                        f"streaming request returned JSON error: {err_text}"
                    )
                raise AutorouteProtocolError(
                    "expected text/event-stream for streaming request, got application/json"
                )
            yield from self._iter_events(response)
        finally:
            response.close()

    def _post(self, payload: dict[str, Any], *, stream: bool) -> requests.Response:
        try:
            response = self.session.post(
                f"{self.base_url}/autoroute",
                headers=self._headers(),
                json=payload,
                timeout=self.timeout,
                stream=stream,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise AutorouteTransportError(
                f"autoroute request failed ({type(exc).__name__}): {self._scrub_secret(str(exc))}"
            ) from None
        if response.status_code != 200:
            try:
                rec_id = self._scrub_secret(response.headers.get("X-Recommendation-ID", ""))
                body = self._scrub_secret(self._read_bounded_text(response))
            finally:
                response.close()
            raise AutorouteHTTPError(response.status_code, body, recommendation_id=rec_id)
        return response

    def _read_bounded_text(self, response: requests.Response) -> str:
        chunks: list[bytes] = []
        total = 0
        try:
            for chunk in response.iter_content(chunk_size=8192):
                if not chunk:
                    continue
                remaining = MAX_ERROR_BODY_BYTES - total
                if remaining <= 0:
                    break
                piece = chunk[:remaining]
                chunks.append(piece)
                total += len(piece)
                if total >= MAX_ERROR_BODY_BYTES:
                    break
        except requests.RequestException as exc:
            raise AutorouteTransportError(
                f"failed reading response body ({type(exc).__name__}): "
                f"{self._scrub_secret(str(exc))}"
            ) from None
        return b"".join(chunks).decode("utf-8", errors="replace")

    def _iter_events(self, response: requests.Response) -> Iterator[StreamEvent]:
        header_rec_id = response.headers.get("X-Recommendation-ID", "")
        partial: list[str] = []
        done = False
        try:
            for sse in iter_sse_events(response.iter_content(chunk_size=4096)):
                if sse.data == "[DONE]":
                    done = True
                    return
                try:
                    err_msg, delta_text, metadata = parse_stream_frame(
                        sse, header_recommendation_id=header_rec_id
                    )
                except AutorouteProtocolError as exc:
                    raise AutorouteProtocolError(self._scrub_secret(str(exc))) from None
                if err_msg is not None:
                    raise AutorouteStreamError(self._scrub_secret(err_msg), "".join(partial))
                if delta_text:
                    partial.append(delta_text)
                    yield ContentDelta(delta_text)
                if metadata is not None:
                    yield MetadataEvent(metadata)
        except requests.RequestException as exc:
            raise AutorouteStreamError(
                f"stream failed ({type(exc).__name__}): {self._scrub_secret(str(exc))}",
                "".join(partial),
            ) from None
        except UnicodeDecodeError as exc:
            raise AutorouteStreamError(
                f"stream contained invalid UTF-8: {self._scrub_secret(str(exc))}",
                "".join(partial),
            ) from None
        if not done:
            raise AutorouteStreamError("stream ended before [DONE]", "".join(partial))

    def _scrub_secret(self, text: str) -> str:
        return text.replace(self._api_key, "***") if self._api_key else text

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if self._organization_id is not None:
            headers["X-Organization-ID"] = self._organization_id
        return headers

    @staticmethod
    def _payload(
        messages: Sequence[MessageInput],
        mode: RoutingMode | str | None,
        *,
        stream: bool,
    ) -> dict[str, Any]:
        if mode is not None and mode not in VALID_MODES:
            raise ValueError(f"mode must be one of {VALID_MODES}, got {mode!r}")
        payload: dict[str, Any] = {
            "messages": _validate_messages(messages),
            "stream": stream,
        }
        if mode is not None:
            payload["mode"] = mode
        return payload
