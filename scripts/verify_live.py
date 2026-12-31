"""Budget-limited live smoke test for the GMI Router /autoroute endpoint.

Sends at most one short request per routing mode (cost, balanced, quality)
and prints the routing_metadata returned for each mode. Requires the
--confirm-live flag and a GMI_API_KEY environment variable; without the flag
it exits before any network call.

Spend control: every attempted request is charged a conservative estimate
against a small budget BEFORE it is sent, and the script stops once the
budget would be exceeded. The estimate is an assumption, not a provider-
enforced limit: the router picks the model, so the real cost of a request is
not known in advance. Treat the budget as a tripwire, not a guarantee.

Run from the repo root:  python -m scripts.verify_live --confirm-live
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from decimal import Decimal

from autoroute_client import (
    VALID_MODES,
    AutorouteClient,
    AutorouteError,
    RouteResponse,
    RoutingMode,
)

MODES: tuple[RoutingMode, ...] = VALID_MODES
PROMPT = "Reply with exactly: OK"
ESTIMATED_BUDGET_USD = Decimal("0.05")
# Conservative per-request estimate used only for the budget tripwire. The
# real cost depends on which model the router selects and is not known here.
ESTIMATED_COST_PER_REQUEST_USD = Decimal("0.01")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--confirm-live",
        action="store_true",
        help="confirm that this makes real, billed API calls (required)",
    )
    return parser.parse_args(argv)


def _validate_response(mode: RoutingMode, response: RouteResponse) -> list[str]:
    problems: list[str] = []
    if not response.content.strip():
        problems.append("empty completion content")
    if not (response.model.strip() or response.routing_metadata.selected_model.strip()):
        problems.append("missing model identifier")
    selected_mode = response.routing_metadata.selected_mode
    if selected_mode and selected_mode != mode:
        problems.append(f"selected_mode={selected_mode!r} does not match requested {mode!r}")
    return problems


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.confirm_live:
        print(
            "Refusing to run: pass --confirm-live to make live, billed API calls.",
            file=sys.stderr,
        )
        return 2
    if not os.environ.get("GMI_API_KEY"):
        print("GMI_API_KEY is not set.", file=sys.stderr)
        return 2
    if len(MODES) * ESTIMATED_COST_PER_REQUEST_USD > ESTIMATED_BUDGET_USD:
        print(
            f"Configuration error: planned spend estimate exceeds ${ESTIMATED_BUDGET_USD:.2f}.",
            file=sys.stderr,
        )
        return 2

    estimated_spend = Decimal("0.00")
    failures = 0
    stopped_early = False

    try:
        client = AutorouteClient()
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    with client:
        for mode in MODES:
            if estimated_spend + ESTIMATED_COST_PER_REQUEST_USD > ESTIMATED_BUDGET_USD:
                print(
                    f"Stopping early: budget of ${ESTIMATED_BUDGET_USD:.2f} would be exceeded.",
                    file=sys.stderr,
                )
                stopped_early = True
                break
            # Charge the estimate up front: a failed request may still be billed.
            estimated_spend += ESTIMATED_COST_PER_REQUEST_USD
            try:
                response = client.route([{"role": "user", "content": PROMPT}], mode=mode)
            except AutorouteError as exc:
                failures += 1
                print(f"[{mode}] request failed: {exc}", file=sys.stderr)
                continue
            print(f"[{mode}] model={response.model} content={response.content!r}")
            print(json.dumps({"routing_metadata": asdict(response.routing_metadata)}, indent=2))
            problems = _validate_response(mode, response)
            if problems:
                failures += 1
                print(
                    f"[{mode}] validation failed: {'; '.join(problems)}",
                    file=sys.stderr,
                )

    print(f"Estimated spend: ${estimated_spend:.2f} (budget ${ESTIMATED_BUDGET_USD:.2f})")
    if failures > 0 or stopped_early:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
