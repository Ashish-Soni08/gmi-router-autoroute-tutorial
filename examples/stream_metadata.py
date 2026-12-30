"""Stream an autoroute response and print the routing metadata.

Streaming is the default on /autoroute: content chunks arrive first, then a
routing_metadata event, then [DONE]. Run from the repo root:

    python -m examples.stream_metadata
"""

from autoroute_client import AutorouteClient, ContentDelta, MetadataEvent

PROMPT = "Give me two tips for writing clear API error messages."


def main() -> None:
    client = AutorouteClient()  # reads GMI_API_KEY from the environment
    print("--- streamed content ---")
    for event in client.stream([{"role": "user", "content": PROMPT}], mode="balanced"):
        if isinstance(event, ContentDelta):
            print(event.text, end="", flush=True)
        elif isinstance(event, MetadataEvent):
            metadata = event.metadata
            print("\n--- routing_metadata ---")
            print(f"selected_model   : {metadata.selected_model}")
            print(f"task_type        : {metadata.task_type}")
            print(f"selected_mode    : {metadata.selected_mode}")
            print(f"fallback_models  : {list(metadata.fallback_models)}")
            print(f"recommendation_id: {metadata.recommendation_id}")


if __name__ == "__main__":
    main()
