"""Exceptions raised by the autoroute client."""


class AutorouteError(Exception):
    """Base class for all autoroute client errors."""


class AutorouteHTTPError(AutorouteError):
    """The endpoint returned a non-200 status code."""

    def __init__(self, status_code: int, body: str) -> None:
        self.status_code = status_code
        self.body = body
        super().__init__(f"autoroute request failed with HTTP {status_code}: {body[:300]}")


class AutorouteTransportError(AutorouteError):
    """The request or stream failed at the transport level (DNS, connection, timeout)."""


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
