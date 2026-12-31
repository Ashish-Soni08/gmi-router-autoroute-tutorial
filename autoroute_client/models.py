"""Typed models and wire-format parsers for /autoroute payloads."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from .errors import AutorouteProtocolError
from .sse import SSEEvent

RoutingMode = Literal["cost", "balanced", "quality"]
VALID_MODES: tuple[RoutingMode, ...] = ("cost", "balanced", "quality")


class Message(TypedDict):
    """One OpenAI-style chat message sent to /autoroute."""

    role: str
    content: str


def _require_dict(value: Any, what: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise AutorouteProtocolError(f"expected {what} to be an object, got {type(value).__name__}")
    return value


def _optional_dict(data: dict[str, Any], key: str, what: str | None = None) -> dict[str, Any]:
    value = data.get(key)
    if value is None:
        return {}
    return _require_dict(value, what or repr(key))


def _optional_str(data: dict[str, Any], key: str, what: str | None = None) -> str:
    value = data.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        label = what or repr(key)
        raise AutorouteProtocolError(f"expected {label} to be a string, got {type(value).__name__}")
    return value


def extract_error_message(error: Any) -> str:
    """Turn a structured or plain error payload into a readable message."""
    if isinstance(error, str):
        return error
    if isinstance(error, dict):
        for key in ("message", "detail", "error"):
            candidate = error.get(key)
            if isinstance(candidate, str) and candidate:
                return candidate
        return json.dumps(error, sort_keys=True)
    return str(error)


@dataclass(frozen=True)
class RoutingMetadata:
    """Routing decision details returned with an autoroute response."""

    selected_model: str
    task_type: str
    fallback_models: tuple[str, ...]
    recommendation_id: str
    selected_mode: str = ""

    @classmethod
    def from_dict(
        cls,
        data: Any,
        *,
        fallback_recommendation_id: str = "",
    ) -> RoutingMetadata:
        obj = _require_dict(data, "routing_metadata")
        fallbacks = obj.get("fallback_models")
        if fallbacks is None:
            fallback_models: tuple[str, ...] = ()
        elif isinstance(fallbacks, list) and all(isinstance(m, str) for m in fallbacks):
            fallback_models = tuple(fallbacks)
        else:
            raise AutorouteProtocolError("expected 'fallback_models' to be a list of strings")
        recommendation_id = _optional_str(obj, "recommendation_id") or fallback_recommendation_id
        return cls(
            selected_model=_optional_str(obj, "selected_model"),
            task_type=_optional_str(obj, "task_type"),
            fallback_models=fallback_models,
            recommendation_id=recommendation_id,
            selected_mode=_optional_str(obj, "selected_mode"),
        )


@dataclass(frozen=True)
class RouteResponse:
    """A non-streaming (stream=false) autoroute response."""

    model: str
    content: str
    routing_metadata: RoutingMetadata

    @classmethod
    def from_dict(
        cls,
        data: Any,
        *,
        header_recommendation_id: str = "",
    ) -> RouteResponse:
        obj = _require_dict(data, "a JSON object response")
        raw_error = obj.get("error")
        if raw_error:
            raise AutorouteProtocolError(
                f"autoroute returned an error payload: {extract_error_message(raw_error)}"
            )
        if "message" not in obj:
            raise AutorouteProtocolError("autoroute response missing required 'message' object")
        message = _require_dict(obj["message"], "'message'")
        if "content" not in message:
            raise AutorouteProtocolError(
                "autoroute response missing required 'message.content' string"
            )
        raw_content = message["content"]
        if not isinstance(raw_content, str):
            raise AutorouteProtocolError(
                f"expected 'message.content' to be a string, got {type(raw_content).__name__}"
            )
        model = _optional_str(obj, "model", "'model'")
        raw_meta = _optional_dict(obj, "routing_metadata", "'routing_metadata'")
        routing_metadata = RoutingMetadata.from_dict(
            raw_meta, fallback_recommendation_id=header_recommendation_id
        )
        if not (model.strip() or routing_metadata.selected_model.strip()):
            raise AutorouteProtocolError(
                "autoroute response missing required 'model' or 'routing_metadata.selected_model'"
            )
        return cls(
            model=model,
            content=raw_content,
            routing_metadata=routing_metadata,
        )


@dataclass(frozen=True)
class ContentDelta:
    """One streamed chunk of assistant content."""

    text: str


@dataclass(frozen=True)
class MetadataEvent:
    """A routing_metadata event emitted by the stream."""

    metadata: RoutingMetadata


StreamEvent = ContentDelta | MetadataEvent


def extract_delta_text(event: dict[str, Any]) -> str:
    """Pull assistant text out of an OpenAI-style streamed chunk."""
    choices = event.get("choices")
    if choices is None:
        return ""
    if not isinstance(choices, list):
        raise AutorouteProtocolError(
            f"expected 'choices' to be a list, got {type(choices).__name__}"
        )
    if not choices:
        return ""
    first = _require_dict(choices[0], "'choices[0]'")
    delta = _optional_dict(first, "delta", "'choices[0].delta'")
    return _optional_str(delta, "content", "'delta.content'")


def parse_stream_frame(
    sse: SSEEvent,
    *,
    header_recommendation_id: str = "",
) -> tuple[str | None, str, RoutingMetadata | None]:
    """Decode one SSE frame into ``(error_message, delta_text, routing_metadata)``.

    Handles wrapped ``{"routing_metadata": {...}}``, bare ``event: routing_metadata``
    frames, frames where ``choices`` and ``routing_metadata`` co-occur, truthy
    ``error`` payloads (while ignoring ``"error": null``), and ``event: error``
    frames with JSON or plain-text payloads.
    """
    if sse.event == "error":
        try:
            parsed: Any = json.loads(sse.data)
        except json.JSONDecodeError:
            return (sse.data or "stream error", "", None)
        if isinstance(parsed, dict) and parsed.get("error"):
            return (extract_error_message(parsed["error"]), "", None)
        return (extract_error_message(parsed), "", None)

    try:
        event: Any = json.loads(sse.data)
    except json.JSONDecodeError as exc:
        if sse.event == "routing_metadata":
            raise AutorouteProtocolError(
                f"routing_metadata SSE event was not valid JSON: {exc}"
            ) from exc
        return (None, "", None)

    if not isinstance(event, dict):
        if sse.event == "routing_metadata":
            raise AutorouteProtocolError(
                f"expected routing_metadata event to be an object, got {type(event).__name__}"
            )
        return (None, "", None)

    raw_error = event.get("error")
    if raw_error:
        return (extract_error_message(raw_error), "", None)

    delta_text = extract_delta_text(event)

    metadata: RoutingMetadata | None = None
    raw_meta = event.get("routing_metadata")
    if raw_meta is not None:
        metadata = RoutingMetadata.from_dict(
            raw_meta, fallback_recommendation_id=header_recommendation_id
        )
    elif sse.event == "routing_metadata" or ("selected_model" in event and "choices" not in event):
        metadata = RoutingMetadata.from_dict(
            event, fallback_recommendation_id=header_recommendation_id
        )

    return (None, delta_text, metadata)
