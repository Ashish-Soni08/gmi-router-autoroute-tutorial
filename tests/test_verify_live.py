"""Offline tests for the guarded live smoke test.

These tests never touch the network: the client class is replaced with a
stub, and the refusal paths return before any client is constructed.
"""

import pytest

from autoroute_client import AutorouteError, RouteResponse, RoutingMetadata
from scripts import verify_live
from scripts.verify_live import ESTIMATED_COST_PER_REQUEST_USD, MODES


class StubClient:
    """Records construction and replays scripted route() outcomes."""

    constructed = 0
    outcomes: list[object] = []

    def __init__(self) -> None:
        type(self).constructed += 1

    def route(self, messages: object, mode: str | None = None) -> RouteResponse:
        outcome = type(self).outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome  # type: ignore[return-value]


@pytest.fixture(autouse=True)
def stub_client(monkeypatch: pytest.MonkeyPatch) -> type[StubClient]:
    StubClient.constructed = 0
    StubClient.outcomes = []
    monkeypatch.setattr(verify_live, "AutorouteClient", StubClient)
    return StubClient


def _ok_response() -> RouteResponse:
    return RouteResponse(
        model="mock/model",
        content="OK",
        routing_metadata=RoutingMetadata(
            selected_model="mock/model",
            task_type="chat",
            fallback_models=(),
            recommendation_id="rec-1",
        ),
    )


def test_refuses_without_confirm_flag(
    stub_client: type[StubClient], capsys: pytest.CaptureFixture[str]
) -> None:
    assert verify_live.main([]) == 2
    assert stub_client.constructed == 0
    assert "confirm" in capsys.readouterr().out.lower()


def test_refuses_without_api_key(
    stub_client: type[StubClient],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("GMI_API_KEY", raising=False)
    assert verify_live.main(["--confirm-live"]) == 2
    assert stub_client.constructed == 0
    assert "GMI_API_KEY" in capsys.readouterr().out


def test_successful_run_prints_metadata(
    stub_client: type[StubClient],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GMI_API_KEY", "test-key")
    stub_client.outcomes = [_ok_response() for _ in MODES]
    assert verify_live.main(["--confirm-live"]) == 0
    out = capsys.readouterr().out
    assert "routing_metadata" in out
    assert "rec-1" in out


def test_failed_attempts_still_count_against_the_budget(
    stub_client: type[StubClient],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Every attempt is charged the estimate up front: a request that fails
    may still be billed, so failures must consume budget too."""
    monkeypatch.setenv("GMI_API_KEY", "test-key")
    stub_client.outcomes = [AutorouteError("boom") for _ in MODES]
    assert verify_live.main(["--confirm-live"]) == 0
    out = capsys.readouterr().out
    expected = len(MODES) * ESTIMATED_COST_PER_REQUEST_USD
    assert f"Estimated spend: ${expected:.2f}" in out
    assert out.count("request failed") == len(MODES)


def test_transport_failures_are_caught(
    stub_client: type[StubClient],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Any AutorouteError (including transport failures) is reported per mode,
    not raised as an uncaught traceback."""
    monkeypatch.setenv("GMI_API_KEY", "test-key")
    stub_client.outcomes = [AutorouteError("connection reset"), _ok_response(), _ok_response()]
    assert verify_live.main(["--confirm-live"]) == 0
    out = capsys.readouterr().out
    assert "connection reset" in out
