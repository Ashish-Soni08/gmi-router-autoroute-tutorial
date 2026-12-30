"""Route an everyday summarization prompt in balanced mode.

Run from the repo root:  python -m examples.route_balanced
"""

from autoroute_client import AutorouteClient

PROMPT = "Summarize this contract in three bullet points."


def main() -> None:
    client = AutorouteClient()  # reads GMI_API_KEY from the environment
    response = client.route([{"role": "user", "content": PROMPT}], mode="balanced")
    print(f"Selected model : {response.routing_metadata.selected_model}")
    print(f"Task type      : {response.routing_metadata.task_type}")
    print(f"Answer         : {response.content}")


if __name__ == "__main__":
    main()
