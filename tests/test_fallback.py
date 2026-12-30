"""Fallback simulation and failure handling."""

import pytest

from autoroute_client import (
    AutorouteClient,
    AutorouteHTTPError,
    AutorouteStreamError,
    ContentDelta,
    MetadataEvent,
)
from tests.mock_router import MockRouter

MESSAGES = [{"role": "user", "content": "hello"}]


def test_simulated_fallback_metadata_parses_with_backup_as_selected_model(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    """In the mock's simulated pre-first-token fallback scenario, the selected
    model in routing_metadata is one of the fallback models. (Parsing check;
    real router fallback behavior is verified separately, live.)"""
    mock_router.scenario = "stream_fallback"
    events = list(client.stream(MESSAGES))
    metadata = next(event.metadata for event in events if isinstance(event, MetadataEvent))
    assert metadata.selected_model == "mock/backup-model"
    assert metadata.selected_model in metadata.fallback_models


def test_mid_stream_error_raises_with_partial_content(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    """When the stream emits an error event after content chunks, the client
    surfaces the tokens received so far on the exception."""
    mock_router.scenario = "mid_stream_error"
    received: list[str] = []
    with pytest.raises(AutorouteStreamError) as excinfo:
        for event in client.stream(MESSAGES):
            if isinstance(event, ContentDelta):
                received.append(event.text)
    assert excinfo.value.partial_content == "Hello, "
    assert "".join(received) == "Hello, "


def test_http_error_raises_with_status(client: AutorouteClient, mock_router: MockRouter) -> None:
    mock_router.scenario = "http_error"
    with pytest.raises(AutorouteHTTPError) as excinfo:
        client.route(MESSAGES, mode="cost")
    assert excinfo.value.status_code == 500


def test_stream_http_error_raises_with_status(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.scenario = "http_error"
    with pytest.raises(AutorouteHTTPError) as excinfo:
        for _ in client.stream(MESSAGES):
            pass
    assert excinfo.value.status_code == 500
