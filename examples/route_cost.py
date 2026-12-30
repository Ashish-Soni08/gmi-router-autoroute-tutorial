"""Route a simple, high-volume style prompt in cost mode.

Run from the repo root:  python -m examples.route_cost
"""

from autoroute_client import AutorouteClient

PROMPT = "What is 17 * 23? Answer with just the number."


def main() -> None:
    client = AutorouteClient()  # reads GMI_API_KEY from the environment
    response = client.route([{"role": "user", "content": PROMPT}], mode="cost")
    print(f"Selected model : {response.routing_metadata.selected_model}")
    print(f"Task type      : {response.routing_metadata.task_type}")
    print(f"Answer         : {response.content}")


if __name__ == "__main__":
    main()
