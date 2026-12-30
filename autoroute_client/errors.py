"""Exceptions raised by the autoroute client."""

from __future__ import annotations


def _sanitize_preview(text: str, limit: int = 300) -> str:
    """Collapse control characters into spaces and cap preview length."""
    cleaned = "".join(" " if ord(ch) < 0x20 or ord(ch) == 0x7F else ch for ch in text[:limit])
    return cleaned.strip()


class AutorouteError(Exception):
    """Base class for all autoroute client errors."""


class AutorouteHTTPError(AutorouteError):
    """The endpoint returned a non-200 status code."""

    def __init__(
        self,
        status_code: int,
        body: str,
        *,
        recommendation_id: str = "",
    ) -> None:
        self.status_code = status_code
        self.body = body
        self.recommendation_id = recommendation_id
        rec_suffix = f" (recommendation_id={recommendation_id})" if recommendation_id else ""
        preview = _sanitize_preview(body)
        super().__init__(f"autoroute request failed with HTTP {status_code}{rec_suffix}: {preview}")


class AutorouteTransportError(AutorouteError):
    """The request failed at the transport level before a stream was established."""


class AutorouteProtocolError(AutorouteError):
    """The endpoint returned a response that does not match the expected shape."""


class AutorouteStreamError(AutorouteError):
    """The stream failed after the response was accepted.

    Carries whatever content arrived before the failure so callers can still
    show the user the partial answer.
    """

    def __init__(self, message: str, partial_content: str) -> None:
        self.partial_content = partial_content
        super().__init__(message)
