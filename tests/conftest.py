import pytest


@pytest.fixture
def anyio_backend():
    return "asyncio"


pytest_plugins = ["tests.api_helpers"]
