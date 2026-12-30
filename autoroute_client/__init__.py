"""Minimal client for the GMI Router /autoroute endpoint.

Endpoint: POST https://console.gmicloud.ai/api/v1/ie/recommendation/autoroute
Auth:     Authorization: Bearer $GMI_API_KEY
"""

from .client import DEFAULT_BASE_URL, VALID_MODES, AutorouteClient
from .errors import AutorouteError, AutorouteHTTPError, AutorouteStreamError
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
    "AutorouteStreamError",
    "ContentDelta",
    "MetadataEvent",
    "RouteResponse",
    "RoutingMetadata",
    "StreamEvent",
]
