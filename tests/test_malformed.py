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


@pytest.mark.parametrize(
    ("payload", "expected_match"),
    [
        ({}, "'message'"),
        ({"status": "ok"}, "'message'"),
        ({"model": "m"}, "'message'"),
        ({"model": "m", "message": None}, "'message'"),
        ({"model": "m", "message": {"role": "assistant"}}, "'message.content'"),
        ({"model": "m", "message": {"role": "assistant", "content": None}}, "'message.content'"),
        ({"message": {"role": "assistant", "content": "hi"}}, "'model'"),
        (
            {
                "model": "   ",
                "message": {"role": "assistant", "content": "hi"},
                "routing_metadata": {"selected_model": ""},
            },
            "'model'",
        ),
    ],
)
def test_missing_required_completion_fields_raise_protocol_error(
    client: AutorouteClient,
    mock_router: MockRouter,
    payload: dict[str, object],
    expected_match: str,
) -> None:
    mock_router.response = json_response(payload)
    with pytest.raises(AutorouteProtocolError, match=expected_match):
        client.route(MESSAGES)


def test_route_accepts_selected_model_when_top_level_model_is_omitted(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = json_response(
        {
            "message": {"role": "assistant", "content": "ok"},
            "routing_metadata": {"selected_model": "provider/model-a"},
        }
    )
    resp = client.route(MESSAGES)
    assert resp.content == "ok"
    assert resp.model == ""
    assert resp.routing_metadata.selected_model == "provider/model-a"
