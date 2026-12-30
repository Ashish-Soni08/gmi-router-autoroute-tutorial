"""Shared runner for the single-prompt routing examples.

Each ``examples.route_<mode>`` module is a thin wrapper around :func:`run`
so the tutorial's documented entry points stay one command per mode. Every
example makes a live, billed API call when run.
"""

from autoroute_client import AutorouteClient, RoutingMode


def run(prompt: str, mode: RoutingMode) -> None:
    """Route ``prompt`` in ``mode`` and print the routing decision and answer."""
    with AutorouteClient() as client:  # reads GMI_API_KEY from the environment
        response = client.route([{"role": "user", "content": prompt}], mode=mode)
    meta = response.routing_metadata
    print(f"Selected model : {meta.selected_model}")
    if meta.selected_mode:
        print(f"Selected mode  : {meta.selected_mode}")
    print(f"Task type      : {meta.task_type}")
    print(f"Answer         : {response.content}")
