"""Typed views over /autoroute request and response payloads."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .errors import AutorouteProtocolError


def _require_dict(value: Any, what: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise AutorouteProtocolError(f"expected {what} to be an object, got {type(value).__name__}")
    return value


def _str_field(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise AutorouteProtocolError(f"expected {key!r} to be a string, got {type(value).__name__}")
    return value


@dataclass(frozen=True)
class RoutingMetadata:
    """Routing decision details returned with an autoroute response."""

    selected_model: str
    task_type: str
    fallback_models: tuple[str, ...]
    recommendation_id: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RoutingMetadata:
        _require_dict(data, "routing_metadata")
        fallbacks = data.get("fallback_models")
        if fallbacks is None:
            fallback_models: tuple[str, ...] = ()
        elif isinstance(fallbacks, list) and all(isinstance(m, str) for m in fallbacks):
            fallback_models = tuple(fallbacks)
        else:
            raise AutorouteProtocolError("expected 'fallback_models' to be a list of strings")
        return cls(
            selected_model=_str_field(data, "selected_model"),
            task_type=_str_field(data, "task_type"),
            fallback_models=fallback_models,
            recommendation_id=_str_field(data, "recommendation_id"),
        )


@dataclass(frozen=True)
class RouteResponse:
    """A non-streaming (stream=false) autoroute response."""

    model: str
    content: str
    routing_metadata: RoutingMetadata


@dataclass(frozen=True)
class ContentDelta:
    """One streamed chunk of assistant content."""

    text: str


@dataclass(frozen=True)
class MetadataEvent:
    """A routing_metadata event emitted by the stream."""

    metadata: RoutingMetadata


StreamEvent = ContentDelta | MetadataEvent
