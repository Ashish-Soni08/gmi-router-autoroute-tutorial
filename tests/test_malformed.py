"""Malformed 200 responses must raise AutorouteProtocolError, not crash with
built-in exceptions or silently coerce invalid types."""

import json

import pytest

from autoroute_client import AutorouteClient, AutorouteProtocolError
from tests.mock_router import MockRouter, json_response, raw_response, sse_frame, sse_response

MESSAGES = [{"role": "user", "content": "hello"}]


def test_invalid_json_body_raises_protocol_error(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = raw_response(b"this is not json")
    with pytest.raises(AutorouteProtocolError, match="not valid JSON"):
        client.route(MESSAGES)


def test_non_object_json_raises_protocol_error(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = raw_response(b'["not", "an", "object"]')
    with pytest.raises(AutorouteProtocolError, match="JSON object"):
        client.route(MESSAGES)


def test_non_object_message_raises_protocol_error(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = json_response({"model": "m", "message": "not-an-object"})
    with pytest.raises(AutorouteProtocolError, match="'message'"):
        client.route(MESSAGES)


def test_falsy_non_object_message_and_metadata_raise_protocol_error(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = json_response({"model": "m", "message": []})
    with pytest.raises(AutorouteProtocolError, match="'message'"):
        client.route(MESSAGES)

    mock_router.response = json_response(
        {
            "model": "m",
            "message": {"role": "assistant", "content": "ok"},
            "routing_metadata": [],
        }
    )
    with pytest.raises(AutorouteProtocolError, match="'routing_metadata'"):
        client.route(MESSAGES)


def test_http_200_error_envelope_raises_protocol_error(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = json_response({"error": {"message": "upstream overloaded"}})
    with pytest.raises(AutorouteProtocolError, match="upstream overloaded"):
        client.route(MESSAGES)


def test_string_fallback_models_raises_protocol_error(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = json_response(
        {
            "model": "m",
            "message": {"role": "assistant", "content": "x"},
            "routing_metadata": {
                "selected_model": "m",
                "task_type": "chat",
                "fallback_models": "mock/backup-model",
                "recommendation_id": "rec-1",
            },
        }
    )
    with pytest.raises(AutorouteProtocolError, match="fallback_models"):
        client.route(MESSAGES)


def test_utf8_json_with_text_plain_content_type_decodes_cleanly(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    body = json.dumps(
        {
            "model": "m",
            "message": {"role": "assistant", "content": "héllo 👋"},
            "routing_metadata": {},
        },
        ensure_ascii=False,
    ).encode("utf-8")
    mock_router.response = raw_response(body, content_type="text/plain")
    resp = client.route(MESSAGES)
    assert resp.content == "héllo 👋"


def test_malformed_stream_choices_and_delta_raise_protocol_error(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = sse_response(
        sse_frame(json.dumps({"choices": "bad"})),
        sse_frame("[DONE]"),
    )
    with pytest.raises(AutorouteProtocolError, match="'choices'"):
        list(client.stream(MESSAGES))

    mock_router.response = sse_response(
        sse_frame(json.dumps({"choices": [{"delta": []}]})),
        sse_frame("[DONE]"),
    )
    with pytest.raises(AutorouteProtocolError, match="'choices\\[0\\]\\.delta'"):
        list(client.stream(MESSAGES))


def test_malformed_event_routing_metadata_raises_protocol_error(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = sse_response(
        sse_frame("not-json", event="routing_metadata"),
        sse_frame("[DONE]"),
    )
    with pytest.raises(AutorouteProtocolError, match="routing_metadata"):
        list(client.stream(MESSAGES))
