"""Offline tests for the guarded live smoke test.

These tests never touch the network: the client class is replaced with a
stub, and the refusal paths return before any client is constructed.
"""

from decimal import Decimal
from types import TracebackType
from typing import ClassVar

import pytest

from autoroute_client import (
    AutorouteError,
    AutorouteTransportError,
    RouteResponse,
    RoutingMetadata,
)
from scripts import verify_live
from scripts.verify_live import ESTIMATED_COST_PER_REQUEST_USD, MODES


class StubClient:
    """Records construction, context-manager cleanup, and replays route() outcomes."""

    constructed: ClassVar[int] = 0
    closed: ClassVar[int] = 0
    modes_called: ClassVar[list[str | None]] = []
    outcomes: ClassVar[list[RouteResponse | Exception]] = []

    def __init__(self) -> None:
        type(self).constructed += 1

    def __enter__(self) -> "StubClient":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        type(self).closed += 1

    def route(self, messages: object, mode: str | None = None) -> RouteResponse:
        del messages
        type(self).modes_called.append(mode)
        outcome = type(self).outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture(autouse=True)
def stub_client(monkeypatch: pytest.MonkeyPatch) -> type[StubClient]:
    StubClient.constructed = 0
    StubClient.closed = 0
    StubClient.modes_called = []
    StubClient.outcomes = []
    monkeypatch.setattr(verify_live, "AutorouteClient", StubClient)
    return StubClient


def _ok_response(mode: str = "balanced") -> RouteResponse:
    return RouteResponse(
        model="mock/model",
        content="OK",
        routing_metadata=RoutingMetadata(
            selected_model="mock/model",
            task_type="chat",
            selected_mode=mode,
            fallback_models=(),
            recommendation_id="rec-1",
        ),
    )


def test_refuses_without_confirm_flag(
    stub_client: type[StubClient], capsys: pytest.CaptureFixture[str]
) -> None:
    assert verify_live.main([]) == 2
    assert stub_client.constructed == 0
    assert "confirm" in capsys.readouterr().err.lower()


def test_refuses_without_api_key(
    stub_client: type[StubClient],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("GMI_API_KEY", raising=False)
    assert verify_live.main(["--confirm-live"]) == 2
    assert stub_client.constructed == 0
    assert "GMI_API_KEY" in capsys.readouterr().err


def test_refuses_when_planned_spend_exceeds_budget(
    stub_client: type[StubClient],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GMI_API_KEY", "test-key")
    monkeypatch.setattr(verify_live, "ESTIMATED_BUDGET_USD", Decimal("0.01"))
    assert verify_live.main(["--confirm-live"]) == 2
    assert stub_client.constructed == 0
    err = capsys.readouterr().err.lower()
    assert "exceeds" in err


def test_refuses_on_invalid_api_key_without_leaking_secret(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from autoroute_client import AutorouteClient

    monkeypatch.setattr(verify_live, "AutorouteClient", AutorouteClient)
    monkeypatch.setenv("GMI_API_KEY", "secret-token\n")
    assert verify_live.main(["--confirm-live"]) == 2
    err = capsys.readouterr().err
    assert "Configuration error" in err
    assert "secret-token" not in err


def test_successful_run_prints_metadata_and_closes_session(
    stub_client: type[StubClient],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GMI_API_KEY", "test-key")
    stub_client.outcomes = [_ok_response(mode) for mode in MODES]
    assert verify_live.main(["--confirm-live"]) == 0
    assert stub_client.closed == 1
    assert stub_client.modes_called == list(MODES)
    out = capsys.readouterr().out
    assert "routing_metadata" in out
    assert "rec-1" in out


def test_all_failed_requests_exit_nonzero_and_count_against_budget(
    stub_client: type[StubClient],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Every attempt is charged up front, session closes, and failure returns 1."""
    monkeypatch.setenv("GMI_API_KEY", "test-key")
    stub_client.outcomes = [AutorouteError("boom") for _ in MODES]
    assert verify_live.main(["--confirm-live"]) == 1
    assert stub_client.closed == 1
    captured = capsys.readouterr()
    expected = len(MODES) * ESTIMATED_COST_PER_REQUEST_USD
    assert f"Estimated spend: ${expected:.2f}" in captured.out
    assert captured.err.count("request failed") == len(MODES)


def test_partial_transport_failure_is_caught_and_exits_nonzero(
    stub_client: type[StubClient],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GMI_API_KEY", "test-key")
    stub_client.outcomes = [
        AutorouteTransportError("connection reset"),
        _ok_response("balanced"),
        _ok_response("quality"),
    ]
    assert verify_live.main(["--confirm-live"]) == 1
    assert stub_client.closed == 1
    captured = capsys.readouterr()
    assert "connection reset" in captured.err
    assert "rec-1" in captured.out


@pytest.mark.parametrize("abbrev_flag", ["--c", "--co", "--confirm"])
def test_rejects_abbreviated_confirm_flag(
    stub_client: type[StubClient],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    abbrev_flag: str,
) -> None:
    monkeypatch.setenv("GMI_API_KEY", "test-key")
    with pytest.raises(SystemExit) as excinfo:
        verify_live.main([abbrev_flag])
    assert excinfo.value.code == 2
    assert stub_client.constructed == 0
    assert "unrecognized arguments" in capsys.readouterr().err


@pytest.mark.parametrize("empty_content", ["", "   \n\t "])
def test_empty_completion_exits_nonzero(
    stub_client: type[StubClient],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    empty_content: str,
) -> None:
    monkeypatch.setenv("GMI_API_KEY", "test-key")
    empty_resp = RouteResponse(
        model="mock/model",
        content=empty_content,
        routing_metadata=RoutingMetadata(
            selected_model="mock/model",
            task_type="chat",
            selected_mode="cost",
            fallback_models=(),
            recommendation_id="rec-1",
        ),
    )
    stub_client.outcomes = [
        empty_resp,
        _ok_response("balanced"),
        _ok_response("quality"),
    ]
    assert verify_live.main(["--confirm-live"]) == 1
    assert stub_client.closed == 1
    assert "empty completion content" in capsys.readouterr().err


def test_missing_model_exits_nonzero(
    stub_client: type[StubClient],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GMI_API_KEY", "test-key")
    no_model_resp = RouteResponse(
        model="",
        content="OK",
        routing_metadata=RoutingMetadata(
            selected_model="",
            task_type="chat",
            selected_mode="cost",
            fallback_models=(),
            recommendation_id="rec-1",
        ),
    )
    stub_client.outcomes = [
        no_model_resp,
        _ok_response("balanced"),
        _ok_response("quality"),
    ]
    assert verify_live.main(["--confirm-live"]) == 1
    assert stub_client.closed == 1
    assert "missing model identifier" in capsys.readouterr().err


def test_mismatched_selected_mode_exits_nonzero(
    stub_client: type[StubClient],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GMI_API_KEY", "test-key")
    stub_client.outcomes = [
        _ok_response("cost"),
        _ok_response("cost"),  # mismatched for balanced
        _ok_response("quality"),
    ]
    assert verify_live.main(["--confirm-live"]) == 1
    assert stub_client.closed == 1
    err = capsys.readouterr().err
    assert "selected_mode='cost'" in err
    assert "'balanced'" in err


def test_omitted_selected_mode_passes_validation(
    stub_client: type[StubClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GMI_API_KEY", "test-key")
    stub_client.outcomes = [_ok_response("") for _ in MODES]
    assert verify_live.main(["--confirm-live"]) == 0
    assert stub_client.closed == 1
