"""Streaming responses: content chunks, then the routing_metadata event."""

from autoroute_client import AutorouteClient, ContentDelta, MetadataEvent
from tests.mock_router import STREAM_METADATA, MockRouter

MESSAGES = [{"role": "user", "content": "hello"}]


def test_stream_yields_deltas_then_metadata(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.scenario = "stream"
    events = list(client.stream(MESSAGES, mode="balanced"))

    deltas = [event.text for event in events if isinstance(event, ContentDelta)]
    assert "".join(deltas) == "Hello, world!"

    metadata_events = [event for event in events if isinstance(event, MetadataEvent)]
    assert len(metadata_events) == 1
    metadata = metadata_events[0].metadata
    assert metadata.selected_model == STREAM_METADATA["selected_model"]
    assert metadata.task_type == STREAM_METADATA["task_type"]
    assert metadata.selected_mode == STREAM_METADATA["selected_mode"]
    assert metadata.fallback_models == tuple(STREAM_METADATA["fallback_models"])
    assert metadata.recommendation_id == STREAM_METADATA["recommendation_id"]


def test_streaming_is_requested_by_default(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.scenario = "stream"
    for _ in client.stream(MESSAGES):
        pass
    assert mock_router.last_request["stream"] is True


def test_stream_stops_at_done(client: AutorouteClient, mock_router: MockRouter) -> None:
    mock_router.scenario = "stream"
    events = list(client.stream(MESSAGES))
    # 2 content deltas + 1 metadata event; nothing after [DONE].
    assert len(events) == 3


def test_stream_skips_non_json_lines(client: AutorouteClient, mock_router: MockRouter) -> None:
    # The parser must ignore non-JSON data lines (e.g. keep-alive comments
    # proxied as data) without dropping the rest of the stream.
    mock_router.scenario = "stream_with_junk"
    events = list(client.stream(MESSAGES))
    deltas = [event.text for event in events if isinstance(event, ContentDelta)]
    assert "".join(deltas) == "Hello, world!"
    assert any(isinstance(event, MetadataEvent) for event in events)
