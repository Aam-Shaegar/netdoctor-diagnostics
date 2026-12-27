import time

import httpx
import pytest

from control.point import create_app
from control.status import TTL, Status, Vote
from control.watch import origin


def test_nd03_independent_quorum_and_age():
    status = Status()
    first = Vote(10, False, True)
    assert status.submit("east", first, 10)
    assert not status.submit("east", first, 11)
    assert status.snapshot(11)["X-ND-Alpha"] == "unknown"
    assert status.submit("west", first, 11)
    assert status.snapshot(11)["X-ND-Alpha"] == "down"
    assert status.snapshot(11)["X-ND-Beta"] == "up"
    assert status.snapshot(10 + TTL)["X-ND-Alpha"] == "unknown"
    assert not status.submit("west", Vote(100, True, True), 90)


def test_disagreement_and_plaintext():
    for value in ["http://untrusted.example", "https://x.example/user", "https://u@localhost"]:
        with pytest.raises(ValueError):
            origin(value)
    status = Status()
    for site, ok in [("east", True), ("west", False)]:
        assert status.submit(site, Vote(20, ok, True), 20)
    assert status.snapshot(20)["X-ND-Alpha"] == "unknown"


@pytest.mark.anyio
async def test_minimal_payload_and_invalid_observer(monkeypatch):
    monkeypatch.delenv("ND_WITNESS_FILE", raising=False)
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        response = await client.head("/v1/ping")
        assert response.status_code == 204
        assert response.headers["X-ND-Alpha"] == "unknown"
        assert not response.content
        load = await client.get("/v1/load")
        assert len(load.content) == 262_144
        payload = {"site": "test", "at": int(time.time()), "alpha": True, "beta": False}
        assert (await client.post("/internal/v1/witness", json=payload)).status_code == 403


@pytest.mark.anyio
async def test_partial_load_shares_budget_with_previous_clients(monkeypatch):
    monkeypatch.delenv("ND_WITNESS_FILE", raising=False)
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        for _ in range(59):
            assert (await client.get("/v1/load")).status_code == 200
        first = await client.get("/v1/load/part")
        assert first.status_code == 200
        assert first.headers["cache-control"] == "no-store, no-transform"
        assert len(first.content) == 32768
        assert (await client.get("/v1/load")).status_code == 429
        for _ in range(7):
            assert len((await client.get("/v1/load/part")).content) == 32768
        blocked = await client.get("/v1/load/part")
        assert blocked.status_code == 429
        assert blocked.headers["retry-after"] == "60"
        assert (await client.head("/v1/ping")).status_code == 204


@pytest.mark.anyio
async def test_status_headers_only_exposed_to_the_configured_origin(monkeypatch):
    site = "https://care.example.org"
    monkeypatch.setenv("ND_INSTALL_ORIGIN", site)
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="https://a.example.org") as client:
        for host in (site, "https://other.example.org"):
            reply = await client.head("/v1/ping", headers={"Origin": host})
            assert reply.status_code == 204
            assert (reply.headers.get("access-control-allow-origin") == host) == (host == site)
            if host == site:
                for name in ("X-ND-Alpha", "X-ND-Beta", "X-ND-Until"):
                    assert name in reply.headers["access-control-expose-headers"]
                assert "access-control-allow-credentials" not in reply.headers
