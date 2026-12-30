"""Route a hard reasoning prompt in quality mode.

Run from the repo root:  python -m examples.route_quality
"""

from autoroute_client import AutorouteClient

PROMPT = (
    "Explain the race condition in a naive two-thread lock-free queue where "
    "the producer writes data then bumps the tail index, and show how release "
    "ordering fixes it. Keep it under 150 words."
)


def main() -> None:
    client = AutorouteClient()  # reads GMI_API_KEY from the environment
    response = client.route([{"role": "user", "content": PROMPT}], mode="quality")
    print(f"Selected model : {response.routing_metadata.selected_model}")
    print(f"Task type      : {response.routing_metadata.task_type}")
    print(f"Answer         : {response.content}")


if __name__ == "__main__":
    main()
