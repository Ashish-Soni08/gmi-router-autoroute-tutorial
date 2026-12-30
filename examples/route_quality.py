"""Route a hard reasoning prompt in quality mode.

Makes a live, billed API call. Run from the repo root:

    python -m examples.route_quality
"""

from examples._demo import run

PROMPT = (
    "Explain the race condition in a naive two-thread lock-free queue where "
    "the producer writes data then bumps the tail index, and show how release "
    "ordering fixes it. Keep it under 150 words."
)


def main() -> None:
    run(PROMPT, mode="quality")


if __name__ == "__main__":
    main()
