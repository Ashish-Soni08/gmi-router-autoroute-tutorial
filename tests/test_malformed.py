"""Malformed 200 responses must raise AutorouteProtocolError, not crash with
built-in exceptions or silently corrupt typed values."""

import pytest

from autoroute_client import AutorouteClient, AutorouteProtocolError
from tests.mock_router import MockRouter

MESSAGES = [{"role": "user", "content": "hello"}]


def test_invalid_json_body_raises_protocol_error(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.scenario = "malformed_json"
    with pytest.raises(AutorouteProtocolError, match="not valid JSON"):
        client.route(MESSAGES)


def test_non_object_json_raises_protocol_error(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.scenario = "malformed_shape"
    with pytest.raises(AutorouteProtocolError, match="JSON object"):
        client.route(MESSAGES)


def test_non_object_message_raises_protocol_error(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.scenario = "malformed_fields"
    with pytest.raises(AutorouteProtocolError, match="'message'"):
        client.route(MESSAGES)


def test_string_fallback_models_raises_protocol_error(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    """A string fallback_models must be rejected, not iterated into a tuple of
    individual characters."""
    mock_router.scenario = "bad_fallback_models"
    with pytest.raises(AutorouteProtocolError, match="fallback_models"):
        client.route(MESSAGES)
