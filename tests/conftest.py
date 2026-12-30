from collections.abc import Iterator

import pytest

from autoroute_client import AutorouteClient
from tests.mock_router import MockRouter


@pytest.fixture()
def mock_router() -> Iterator[MockRouter]:
    router = MockRouter()
    router.start()
    yield router
    router.stop()


@pytest.fixture()
def client(mock_router: MockRouter) -> Iterator[AutorouteClient]:
    with AutorouteClient(api_key="test-key", base_url=mock_router.url) as autoroute_client:
        yield autoroute_client
