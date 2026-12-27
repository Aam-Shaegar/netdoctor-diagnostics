from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet

from server.app import create
from server.transport.install import origin
from tests.install import fixture


@pytest.mark.anyio
async def test_public_page_keeps_test_package_on_loopback(tmp_path):
    publication = fixture(tmp_path)
    point = "http://127.0.0.1:8711"
    app = create("", Fernet.generate_key(), publication=publication, web_point=point)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
    ) as client:
        meta = await client.get("/install/info.json")
        assert meta.json()["channel"] == "test"
        assert "connect-src 'self' " + point in meta.headers["content-security-policy"]
        assert point not in (await client.get("/health/live")).headers["content-security-policy"]
        path = "/downloads/" + publication.artifacts[0].file
        assert (await client.get(path)).content == publication.contents[
            publication.artifacts[0].file
        ]
        assert (await client.get("/downloads/secret.key")).status_code == 404
        for headers in [
            {"Host": "public.example"},
            {"Forwarded": "for=client"},
            {"X-Forwarded-For": "client"},
        ]:
            private = (await client.get("/install/info.json", headers=headers)).json()
            assert not private["point"] and not private["artifacts"]
            assert (await client.get(path, headers=headers)).status_code == 404


@pytest.mark.parametrize(
    "value",
    [
        "http://example.test",
        "https://invalid@localhost",
        "https://point.test/path",
        "https://point.test:99999",
        "https://point.test; *",
        "https://point.test?x=1",
    ],
)
def test_origin_rejects_non_origin_values(value):
    with pytest.raises(ValueError):
        origin(value)


@pytest.mark.anyio
async def test_no_catalog_is_explicit():
    app = create("", Fernet.generate_key(), web_point="https://control.example")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://example.test"
    ) as client:
        info = (await client.get("/install/info.json")).json()
        assert info["point"] == "https://control.example" and info["publisher"] is None
        assert not info["artifacts"]
        assert (await client.get("/downloads/catalog.sig")).status_code == 404


def test_edge_publishes_only_public_paths():
    edge = (Path(__file__).parents[1] / "deploy/service.Caddyfile").read_text()
    rules = [line.strip().split()[2:] for line in edge.splitlines() if "@allowed path " in line]
    assert len(rules) == 1
    assert set(rules[0]) == {
        "/api/v1/*",
        "/portal",
        "/portal/*",
        "/install",
        "/install/*",
        "/downloads/*",
    }
    assert "respond 404" in edge
