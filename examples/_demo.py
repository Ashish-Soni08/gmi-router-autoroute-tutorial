"""Shared runner for the single-prompt routing examples.

Each ``examples.route_<mode>`` module is a thin wrapper around :func:`run`
so the tutorial's documented entry points stay one command per mode. Every
example makes a live, billed API call when run.
"""

from autoroute_client import AutorouteClient


def run(prompt: str, mode: str) -> None:
    """Route ``prompt`` in ``mode`` and print the routing decision and answer."""
    with AutorouteClient() as client:  # reads GMI_API_KEY from the environment
        response = client.route([{"role": "user", "content": prompt}], mode=mode)
    print(f"Selected model : {response.routing_metadata.selected_model}")
    print(f"Task type      : {response.routing_metadata.task_type}")
    print(f"Answer         : {response.content}")
