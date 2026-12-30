"""Route a simple, high-volume style prompt in cost mode.

Makes a live, billed API call. Run from the repo root:

    python -m examples.route_cost
"""

from examples._demo import run

PROMPT = "What is 17 * 23? Answer with just the number."


def main() -> None:
    run(PROMPT, mode="cost")


if __name__ == "__main__":
    main()
