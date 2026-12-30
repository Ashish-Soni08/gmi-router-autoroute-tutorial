"""Minimal client for the GMI Router /autoroute endpoint.

Endpoint: POST https://console.gmicloud.ai/api/v1/ie/recommendation/autoroute
Auth:     Authorization: Bearer $GMI_API_KEY
"""

from .client import DEFAULT_BASE_URL, VALID_MODES, AutorouteClient
from .errors import (
    AutorouteError,
    AutorouteHTTPError,
    AutorouteProtocolError,
    AutorouteStreamError,
    AutorouteTransportError,
)
from .models import (
    ContentDelta,
    MetadataEvent,
    RouteResponse,
    RoutingMetadata,
    StreamEvent,
)

__all__ = [
    "DEFAULT_BASE_URL",
    "VALID_MODES",
    "AutorouteClient",
    "AutorouteError",
    "AutorouteHTTPError",
    "AutorouteProtocolError",
    "AutorouteStreamError",
    "AutorouteTransportError",
    "ContentDelta",
    "MetadataEvent",
    "RouteResponse",
    "RoutingMetadata",
    "StreamEvent",
]
