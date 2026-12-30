"""Fallback simulation, structured stream errors, HTTP errors, and redirects."""

import pytest

from autoroute_client import (
    AutorouteClient,
    AutorouteHTTPError,
    AutorouteStreamError,
    ContentDelta,
    MetadataEvent,
)
from tests.mock_router import (
    FALLBACK_METADATA,
    MockRouter,
    json_response,
    raw_response,
    stream_frames,
)

MESSAGES = [{"role": "user", "content": "hello"}]


def test_simulated_fallback_metadata_parses_with_backup_as_selected_model(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = stream_frames(["backup response"], metadata=FALLBACK_METADATA)
    events = list(client.stream(MESSAGES))
    metadata = next(event.metadata for event in events if isinstance(event, MetadataEvent))
    assert metadata.selected_model == "mock/backup-model"
    assert metadata.selected_model in metadata.fallback_models


def test_mid_stream_error_raises_readable_message_with_partial_content(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = stream_frames(
        ["Hello, "],
        metadata=None,
        error={"message": "upstream model failed"},
    )
    received: list[str] = []
    with pytest.raises(AutorouteStreamError) as excinfo:
        for event in client.stream(MESSAGES):
            if isinstance(event, ContentDelta):
                received.append(event.text)
    assert str(excinfo.value) == "upstream model failed"
    assert excinfo.value.partial_content == "Hello, "
    assert "".join(received) == "Hello, "


def test_http_error_raises_with_status_and_recommendation_id(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = json_response(
        {"error": "model generation failed"},
        status=500,
        headers={"X-Recommendation-ID": "rec-err-500"},
    )
    with pytest.raises(AutorouteHTTPError) as excinfo:
        client.route(MESSAGES, mode="cost")
    assert excinfo.value.status_code == 500
    assert excinfo.value.recommendation_id == "rec-err-500"
    assert "rec-err-500" in str(excinfo.value)


def test_stream_http_error_raises_with_status(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = json_response({"error": "model generation failed"}, status=500)
    with pytest.raises(AutorouteHTTPError) as excinfo:
        list(client.stream(MESSAGES))
    assert excinfo.value.status_code == 500


def test_redirects_are_not_followed(client: AutorouteClient, mock_router: MockRouter) -> None:
    mock_router.response = raw_response(
        b"redirected",
        status=307,
        content_type="text/plain",
        headers={"Location": "http://127.0.0.1:9/other"},
    )
    with pytest.raises(AutorouteHTTPError) as excinfo:
        client.route(MESSAGES)
    assert excinfo.value.status_code == 307
    assert len(mock_router.requests) == 1
