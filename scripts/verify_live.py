"""Spend-capped live smoke test for the GMI Router /autoroute endpoint.

Sends at most one short request per routing mode (cost, balanced, quality),
enforces a hard estimated-spend cap of $0.05, and prints the routing_metadata
returned for each mode. Requires the --confirm-live flag and a GMI_API_KEY
environment variable; without the flag it exits before any network call.

Run from the repo root:  python -m scripts.verify_live --confirm-live
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict

from autoroute_client import AutorouteClient, AutorouteError

MODES: tuple[str, ...] = ("cost", "balanced", "quality")
PROMPT = "Reply with exactly: OK"
MAX_SPEND_USD = 0.05
# Conservative per-request upper bound used only to enforce the hard spend
# cap. The real cost depends on which model the router selects.
ESTIMATED_COST_PER_REQUEST_USD = 0.01


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--confirm-live",
        action="store_true",
        help="confirm that this makes real, billed API calls (required)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.confirm_live:
        print("Refusing to run: pass --confirm-live to make live, billed API calls.")
        return 2
    if not os.environ.get("GMI_API_KEY"):
        print("GMI_API_KEY is not set.")
        return 2
    if len(MODES) * ESTIMATED_COST_PER_REQUEST_USD > MAX_SPEND_USD:
        print(f"Configuration error: planned spend exceeds the ${MAX_SPEND_USD:.2f} cap.")
        return 2

    client = AutorouteClient()
    estimated_spend = 0.0
    for mode in MODES:
        if estimated_spend + ESTIMATED_COST_PER_REQUEST_USD > MAX_SPEND_USD:
            print(f"Stopping early: next request would exceed the ${MAX_SPEND_USD:.2f} cap.")
            break
        try:
            response = client.route([{"role": "user", "content": PROMPT}], mode=mode)
        except AutorouteError as exc:
            print(f"[{mode}] request failed: {exc}")
            continue
        estimated_spend += ESTIMATED_COST_PER_REQUEST_USD
        print(f"[{mode}] model={response.model} content={response.content!r}")
        print(json.dumps({"routing_metadata": asdict(response.routing_metadata)}, indent=2))

    print(f"Estimated spend: ${estimated_spend:.2f} (hard cap ${MAX_SPEND_USD:.2f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
