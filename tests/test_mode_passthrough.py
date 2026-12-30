"""Mode passthrough and request shape: the client must send the requested
routing mode, the bearer token, and the right path."""

import pytest

from autoroute_client import AutorouteClient
from tests.mock_router import MockRouter

MESSAGES = [{"role": "user", "content": "hi"}]


@pytest.mark.parametrize("mode", ["cost", "balanced", "quality"])
def test_mode_is_sent(client: AutorouteClient, mock_router: MockRouter, mode: str) -> None:
    mock_router.scenario = "json"
    client.route(MESSAGES, mode=mode)
    assert mock_router.last_request["mode"] == mode
    assert mock_router.last_request["stream"] is False
    assert mock_router.last_request["messages"] == MESSAGES


def test_mode_is_omitted_by_default(client: AutorouteClient, mock_router: MockRouter) -> None:
    mock_router.scenario = "json"
    client.route(MESSAGES)
    assert "mode" not in mock_router.last_request


def test_invalid_mode_is_rejected(client: AutorouteClient, mock_router: MockRouter) -> None:
    with pytest.raises(ValueError, match="mode"):
        client.route(MESSAGES, mode="fastest")
    assert mock_router.request_count == 0  # rejected client-side, no request sent


def test_bearer_token_and_path_are_sent(client: AutorouteClient, mock_router: MockRouter) -> None:
    mock_router.scenario = "json"
    client.route(MESSAGES)
    assert mock_router.last_headers["Authorization"] == "Bearer test-key"
    assert mock_router.last_headers["Content-Type"] == "application/json"
    assert mock_router.last_path == "/autoroute"


def test_bearer_token_is_sent_when_streaming(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.scenario = "stream"
    for _ in client.stream(MESSAGES):
        pass
    assert mock_router.last_headers["Authorization"] == "Bearer test-key"
    assert mock_router.last_path == "/autoroute"


def test_missing_api_key_is_rejected(
    mock_router: MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GMI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GMI_API_KEY"):
        AutorouteClient(base_url=mock_router.url)
    assert mock_router.request_count == 0
