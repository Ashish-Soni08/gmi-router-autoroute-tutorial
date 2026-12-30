"""Mode passthrough: the client must send the requested routing mode."""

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
