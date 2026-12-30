"""Typed views over /autoroute request and response payloads."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RoutingMetadata:
    """Routing decision details returned with every autoroute response."""

    selected_model: str
    task_type: str
    selected_mode: str
    fallback_models: tuple[str, ...]
    recommendation_id: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RoutingMetadata:
        fallbacks = data.get("fallback_models") or []
        return cls(
            selected_model=str(data.get("selected_model", "")),
            task_type=str(data.get("task_type", "")),
            selected_mode=str(data.get("selected_mode", "")),
            fallback_models=tuple(str(model) for model in fallbacks),
            recommendation_id=str(data.get("recommendation_id", "")),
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
    """The routing_metadata event emitted after the content chunks."""

    metadata: RoutingMetadata


StreamEvent = ContentDelta | MetadataEvent
