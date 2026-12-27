import os

import httpx
import pytest

from server.app import create
from tests.api_helpers import Harness, isolated, restricted


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def database():
    dsn = os.getenv("ND_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Не задана ND_TEST_DATABASE_URL")
    with isolated(dsn) as active:
        yield active


@pytest.fixture
async def api(database, tmp_path):
    harness = Harness(database, tmp_path)
    app = create(restricted(database), harness.key, lambda: harness.now)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://localhost/api/v1/",
            headers={"X-ND-Client": "0.1.0"},
        ) as client,
    ):
        harness.http = client
        yield harness
