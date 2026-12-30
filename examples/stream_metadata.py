"""Stream an autoroute response and print the routing metadata.

Streaming is the default on /autoroute. Makes a live, billed API call.
Run from the repo root:

    python -m examples.stream_metadata
"""

import sys

from autoroute_client import AutorouteClient, AutorouteStreamError, ContentDelta, MetadataEvent

PROMPT = "Give me two tips for writing clear API error messages."


def main() -> None:
    with AutorouteClient() as client:  # reads GMI_API_KEY from the environment
        print("--- streamed content ---")
        streamed_any = False
        try:
            for event in client.stream([{"role": "user", "content": PROMPT}], mode="balanced"):
                if isinstance(event, ContentDelta):
                    print(event.text, end="", flush=True)
                    streamed_any = True
                elif isinstance(event, MetadataEvent):
                    if streamed_any:
                        print()
                        streamed_any = False
                    metadata = event.metadata
                    print("--- routing_metadata ---")
                    print(f"selected_model   : {metadata.selected_model}")
                    if metadata.selected_mode:
                        print(f"selected_mode    : {metadata.selected_mode}")
                    print(f"task_type        : {metadata.task_type}")
                    print(f"fallback_models  : {list(metadata.fallback_models)}")
                    print(f"recommendation_id: {metadata.recommendation_id}")
        except AutorouteStreamError as exc:
            if streamed_any:
                print()
            print(f"Stream interrupted: {exc}", file=sys.stderr)
            if exc.partial_content:
                print(
                    f"Partial output preserved ({len(exc.partial_content)} chars).", file=sys.stderr
                )
            sys.exit(1)
        if streamed_any:
            print()


if __name__ == "__main__":
    main()
