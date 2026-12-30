"""Streaming responses: deltas, routing_metadata variants, [DONE], and EOF."""

import json

import pytest

from autoroute_client import (
    AutorouteClient,
    AutorouteProtocolError,
    AutorouteStreamError,
    ContentDelta,
    MetadataEvent,
)
from tests.mock_router import (
    STREAM_METADATA,
    MockRouter,
    json_response,
    sse_frame,
    sse_response,
    stream_frames,
)

MESSAGES = [{"role": "user", "content": "hello"}]


def test_stream_yields_deltas_then_metadata(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = stream_frames(["Hello, ", "world!"])
    events = list(client.stream(MESSAGES, mode="balanced"))

    deltas = [event.text for event in events if isinstance(event, ContentDelta)]
    assert "".join(deltas) == "Hello, world!"

    metadata_events = [event for event in events if isinstance(event, MetadataEvent)]
    assert len(metadata_events) == 1
    metadata = metadata_events[0].metadata
    assert metadata.selected_model == STREAM_METADATA["selected_model"]
    assert metadata.selected_mode == STREAM_METADATA["selected_mode"]
    assert metadata.task_type == STREAM_METADATA["task_type"]
    assert metadata.fallback_models == tuple(STREAM_METADATA["fallback_models"])
    assert metadata.recommendation_id == STREAM_METADATA["recommendation_id"]


def test_streaming_is_requested_by_default(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = stream_frames(["ok"])
    list(client.stream(MESSAGES))
    assert mock_router.last_request.body["stream"] is True


def test_stream_decodes_utf8_without_charset(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = stream_frames(["héllo, ", "wörld 👋"])
    events = list(client.stream(MESSAGES))
    deltas = [event.text for event in events if isinstance(event, ContentDelta)]
    assert "".join(deltas) == "héllo, wörld 👋"


def test_stream_reassembles_multiline_data_event(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = sse_response(
        b'data: {"choices": [{"delta": {"content": "multi-"}}\ndata: ]}\n\n',
        sse_frame(json.dumps({"routing_metadata": STREAM_METADATA})),
        sse_frame("[DONE]"),
    )
    events = list(client.stream(MESSAGES))
    deltas = [event.text for event in events if isinstance(event, ContentDelta)]
    assert deltas == ["multi-"]
    assert any(isinstance(event, MetadataEvent) for event in events)


def test_stream_stops_at_done(client: AutorouteClient, mock_router: MockRouter) -> None:
    """Content emitted after [DONE] must never be yielded."""
    mock_router.response = stream_frames(
        ["Hello, "],
        post_done={"choices": [{"delta": {"content": "AFTER-DONE"}}]},
    )
    events = list(client.stream(MESSAGES))
    deltas = [event.text for event in events if isinstance(event, ContentDelta)]
    assert deltas == ["Hello, "]
    assert len(events) == 2


def test_stream_skips_non_json_lines(client: AutorouteClient, mock_router: MockRouter) -> None:
    mock_router.response = stream_frames(["Hello, ", "world!"], junk_before_first=True)
    events = list(client.stream(MESSAGES))
    deltas = [event.text for event in events if isinstance(event, ContentDelta)]
    assert "".join(deltas) == "Hello, world!"
    assert any(isinstance(event, MetadataEvent) for event in events)


def test_stream_ignores_null_error_and_null_routing_metadata(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    """Healthy SSE chunks carrying '\"error\": null' or '\"routing_metadata\": null'
    must NOT abort the stream."""
    mock_router.response = sse_response(
        sse_frame(
            json.dumps(
                {
                    "choices": [{"delta": {"content": "healthy "}}],
                    "error": None,
                    "routing_metadata": None,
                }
            )
        ),
        sse_frame(
            json.dumps(
                {
                    "choices": [{"delta": {"content": "stream"}}],
                    "error": False,
                }
            )
        ),
        sse_frame(json.dumps({"routing_metadata": STREAM_METADATA})),
        sse_frame("[DONE]"),
    )
    events = list(client.stream(MESSAGES))
    deltas = [event.text for event in events if isinstance(event, ContentDelta)]
    assert "".join(deltas) == "healthy stream"
    assert sum(isinstance(event, MetadataEvent) for event in events) == 1


def test_stream_preserves_delta_when_choices_and_metadata_cooccur(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    """A single SSE frame with both choices and routing_metadata must yield both."""
    mock_router.response = sse_response(
        sse_frame(
            json.dumps(
                {
                    "choices": [{"delta": {"content": "final token"}}],
                    "routing_metadata": STREAM_METADATA,
                }
            )
        ),
        sse_frame("[DONE]"),
    )
    events = list(client.stream(MESSAGES))
    assert events == [
        ContentDelta("final token"),
        MetadataEvent(next(event.metadata for event in events if isinstance(event, MetadataEvent))),
    ]


def test_stream_parses_bare_event_routing_metadata_with_header_fallback(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    """Bare 'event: routing_metadata' frames with top-level fields and
    fallback_models=null must parse cleanly and fall back to X-Recommendation-ID."""
    bare_meta = {
        "selected_model": "provider/model-x",
        "task_type": "coding",
        "selected_mode": "quality",
        "fallback_models": None,
    }
    mock_router.response = sse_response(
        sse_frame(json.dumps({"choices": [{"delta": {"content": "ok"}}]})),
        sse_frame(json.dumps(bare_meta), event="routing_metadata"),
        sse_frame("[DONE]"),
        headers={"X-Recommendation-ID": "rec-from-header"},
    )
    events = list(client.stream(MESSAGES))
    metadata = next(event.metadata for event in events if isinstance(event, MetadataEvent))
    assert metadata.selected_model == "provider/model-x"
    assert metadata.task_type == "coding"
    assert metadata.selected_mode == "quality"
    assert metadata.fallback_models == ()
    assert metadata.recommendation_id == "rec-from-header"


def test_stream_handles_event_error_frames(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = sse_response(
        sse_frame(json.dumps({"choices": [{"delta": {"content": "partial "}}]})),
        sse_frame("upstream stream interrupted", event="error"),
    )
    with pytest.raises(AutorouteStreamError, match="upstream stream interrupted") as excinfo:
        list(client.stream(MESSAGES))
    assert excinfo.value.partial_content == "partial "


def test_stream_eof_without_done_raises_with_partial_content(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    """Truncated SSE streams ending before [DONE] must raise AutorouteStreamError."""
    mock_router.response = stream_frames(["partial ", "output"], include_done=False)
    received: list[str] = []
    with pytest.raises(AutorouteStreamError, match=r"\[DONE\]") as excinfo:
        for event in client.stream(MESSAGES):
            if isinstance(event, ContentDelta):
                received.append(event.text)
    assert excinfo.value.partial_content == "partial output"
    assert "".join(received) == "partial output"


def test_stream_rejects_json_content_type_on_http_200(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = json_response({"error": {"message": "streaming disabled"}})
    with pytest.raises(AutorouteProtocolError, match="streaming disabled"):
        list(client.stream(MESSAGES))
