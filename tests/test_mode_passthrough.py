"""Mode passthrough, headers, response metadata, and constructor/input validation."""

import pytest

from autoroute_client import AutorouteClient
from tests.mock_router import DEFAULT_JSON_RESPONSE, MockRouter, json_response, stream_frames

MESSAGES = [{"role": "user", "content": "hi"}]


@pytest.mark.parametrize("mode", ["cost", "balanced", "quality"])
def test_mode_is_sent_on_route(client: AutorouteClient, mock_router: MockRouter, mode: str) -> None:
    mock_router.response = DEFAULT_JSON_RESPONSE
    client.route(MESSAGES, mode=mode)
    assert mock_router.last_request.body["mode"] == mode
    assert mock_router.last_request.body["stream"] is False
    assert mock_router.last_request.body["messages"] == MESSAGES


@pytest.mark.parametrize("mode", ["cost", "balanced", "quality"])
def test_mode_is_sent_on_stream(
    client: AutorouteClient, mock_router: MockRouter, mode: str
) -> None:
    mock_router.response = stream_frames(["ok"])
    list(client.stream(MESSAGES, mode=mode))
    assert mock_router.last_request.body["mode"] == mode
    assert mock_router.last_request.body["stream"] is True


def test_mode_is_omitted_by_default(client: AutorouteClient, mock_router: MockRouter) -> None:
    mock_router.response = DEFAULT_JSON_RESPONSE
    client.route(MESSAGES)
    assert "mode" not in mock_router.last_request.body


def test_invalid_mode_is_rejected_eagerly(client: AutorouteClient, mock_router: MockRouter) -> None:
    with pytest.raises(ValueError, match="mode"):
        client.route(MESSAGES, mode="fastest")
    with pytest.raises(ValueError, match="mode"):
        # Eager validation: stream() raises at call time, not on next().
        client.stream(MESSAGES, mode="fastest")
    assert len(mock_router.requests) == 0


def test_bearer_token_path_and_organization_header(mock_router: MockRouter) -> None:
    mock_router.response = DEFAULT_JSON_RESPONSE
    with AutorouteClient(
        api_key="test-key",
        base_url=mock_router.url,
        organization_id="org-42",
    ) as org_client:
        org_client.route(MESSAGES)
    assert mock_router.last_request.headers["Authorization"] == "Bearer test-key"
    assert mock_router.last_request.headers["Content-Type"] == "application/json"
    assert mock_router.last_request.headers["X-Organization-ID"] == "org-42"
    assert mock_router.last_request.path == "/autoroute"


def test_bearer_token_is_sent_when_streaming(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = stream_frames(["ok"])
    list(client.stream(MESSAGES))
    assert mock_router.last_request.headers["Authorization"] == "Bearer test-key"
    assert mock_router.last_request.path == "/autoroute"


def test_route_uses_recommendation_id_header_fallback_and_null_fallbacks(
    client: AutorouteClient, mock_router: MockRouter
) -> None:
    mock_router.response = json_response(
        {
            "model": "provider/model-a",
            "message": {"role": "assistant", "content": "done"},
            "routing_metadata": {
                "selected_model": "provider/model-a",
                "task_type": "qa",
                "selected_mode": "cost",
                "fallback_models": None,
            },
        },
        headers={"X-Recommendation-ID": "rec-header-99"},
    )
    resp = client.route(MESSAGES, mode="cost")
    assert resp.routing_metadata.selected_mode == "cost"
    assert resp.routing_metadata.fallback_models == ()
    assert resp.routing_metadata.recommendation_id == "rec-header-99"


def test_missing_api_key_is_rejected(
    mock_router: MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GMI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GMI_API_KEY"):
        AutorouteClient(base_url=mock_router.url)
    assert len(mock_router.requests) == 0


def test_explicit_empty_api_key_does_not_fallback_to_env(
    mock_router: MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GMI_API_KEY", "env-secret-key")
    with pytest.raises(ValueError, match="api_key"):
        AutorouteClient(api_key="", base_url=mock_router.url)


@pytest.mark.parametrize(
    "bad_key",
    ["secret\nkey", "secret\rkey", "secret key", "   ", "secret-\u2014key"],
)
def test_invalid_api_key_rejected_without_leaking_secret(bad_key: str) -> None:
    with pytest.raises(ValueError) as excinfo:
        AutorouteClient(api_key=bad_key, base_url="https://example.com")
    assert bad_key not in str(excinfo.value)
    assert "secret" not in str(excinfo.value)


def test_repr_redacts_api_key() -> None:
    with AutorouteClient(api_key="super-secret-value", base_url="https://example.com") as c:
        rendered = repr(c)
    assert "super-secret-value" not in rendered
    assert "***" in rendered


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "ftp://example.com/api",
        "file:///etc/passwd",
        "https://user:topsecret@example.com/api",
        "https://example.com/api?foo=bar",
        "https://example.com/api#frag",
        "https://example.com/api\n",
        "not-a-url",
    ],
)
def test_invalid_base_url_is_rejected_safely(bad_url: str) -> None:
    with pytest.raises(ValueError) as excinfo:
        AutorouteClient(api_key="test-key", base_url=bad_url)
    assert "topsecret" not in str(excinfo.value)


@pytest.mark.parametrize(
    "bad_timeout",
    [0, -1, True, float("nan"), float("inf"), (1.0, 0.0)],
)
def test_invalid_timeout_is_rejected(bad_timeout: object) -> None:
    with pytest.raises(ValueError, match="timeout"):
        AutorouteClient(
            api_key="test-key",
            base_url="https://example.com",
            timeout=bad_timeout,  # type: ignore[arg-type]
        )


def test_invalid_organization_id_is_rejected() -> None:
    with pytest.raises(ValueError, match="organization_id") as excinfo:
        AutorouteClient(
            api_key="test-key",
            base_url="https://example.com",
            organization_id="org-secret\r\nX-Injected: 1",
        )
    assert "org-secret" not in str(excinfo.value)


@pytest.mark.parametrize(
    "bad_messages",
    [
        "hello",
        [],
        [{"role": "", "content": "hi"}],
        [{"role": "user", "content": 123}],
        ["not-a-mapping"],
    ],
)
def test_invalid_messages_rejected_before_network(
    client: AutorouteClient, mock_router: MockRouter, bad_messages: object
) -> None:
    with pytest.raises(ValueError, match="messages"):
        client.route(bad_messages)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="messages"):
        client.stream(bad_messages)  # type: ignore[arg-type]
    assert len(mock_router.requests) == 0
