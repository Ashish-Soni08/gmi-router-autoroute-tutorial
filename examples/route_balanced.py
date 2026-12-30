"""Route an everyday summarization prompt in balanced mode.

Makes a live, billed API call. Run from the repo root:

    python -m examples.route_balanced
"""

from examples._demo import run

PROMPT = "Summarize this contract in three bullet points."


def main() -> None:
    run(PROMPT, mode="balanced")


if __name__ == "__main__":
    main()
