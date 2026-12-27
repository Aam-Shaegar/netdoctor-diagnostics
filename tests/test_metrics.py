import secrets
from datetime import timedelta

import httpx
import psycopg
import pytest

from common.files import private, secret
from control.point import create_app
from server.app import create
from server.database import Database
from tests.api_helpers import Harness, restricted


def enable(monkeypatch, root):
    key = secrets.token_urlsafe(32)
    path = root / "metrics"
    private(path, key.encode())
    monkeypatch.setenv("ND_METRICS_FILE", str(path))
    return {"Authorization": "Bearer " + key}


@pytest.mark.anyio
async def test_scrape_disabled_by_default_and_never_uses_raw_labels(tmp_path, monkeypatch):
    monkeypatch.delenv("ND_METRICS_FILE", raising=False)
    headers = enable(monkeypatch, tmp_path)
    configured = create_app()
    monkeypatch.delenv("ND_METRICS_FILE")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="http://localhost"
    ) as client:
        assert (await client.get("/internal/metrics", headers=headers)).status_code == 404
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=configured), base_url="http://localhost"
    ) as client:
        assert (await client.head("/v1/ping")).status_code == 204
        assert (await client.get("/internal/metrics")).status_code == 404
        assert (await client.get("/v1/private-case?key=hidden-query")).status_code == 404
        response = await client.get("/internal/metrics", headers=headers)
        assert response.status_code == 200
        assert 'netdoctor_http_requests_total{family="v1",status="2xx"} 1.0' in response.text
        assert 'netdoctor_http_requests_total{family="v1",status="4xx"} 1.0' in response.text
        assert 'netdoctor_http_request_seconds_count{family="v1"} 2.0' in response.text
        assert all(
            value not in response.text
            for value in (
                "private-case",
                "hidden-query",
                headers["Authorization"],
                "127.0.0.1",
                "queue_pending",
            )
        )


def test_access_files_are_bounded_and_have_owner_only_permissions(tmp_path, monkeypatch):
    path = tmp_path / "metrics"
    monkeypatch.setenv("ND_METRICS_FILE", str(path))
    private(path, b"x" * 31)
    with pytest.raises(ValueError):
        create_app()
    path.write_bytes(b"x" * 1_048_577)
    with pytest.raises(ValueError):
        secret(path)
    path.chmod(0o644)
    path.write_bytes(b"y" * 32)
    with pytest.raises(ValueError):
        secret(path)
    link = tmp_path / "copy"
    link.symlink_to(path)
    with pytest.raises(ValueError):
        secret(link)


@pytest.mark.anyio
async def test_worker_updates_aggregate_not_case_data(monkeypatch, tmp_path, database):
    headers = enable(monkeypatch, tmp_path)
    api = Harness(database, tmp_path)
    with psycopg.connect(database) as owner:
        owner.execute("UPDATE organizations SET integration=true")
    app = create(restricted(database), api.key)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost/api/v1/"
        ) as client,
    ):
        api.http = client
        url = "http://localhost/internal/metrics"
        for org in ("north", "south"):
            await api.case(await api.login(org=org), "PRIVATE-22", "unreported-line")
        assert (
            "netdoctor_worker_last_success_seconds 0.0"
            in (await client.get(url, headers=headers)).text
        )
        with psycopg.connect(database) as owner:
            owner.execute(
                "UPDATE dispatch SET dead=true,occurred_at=occurred_at-%s WHERE org=(SELECT id FROM organizations WHERE slug='south')",
                (timedelta(seconds=80),),
            )
        worker = Database(restricted(database, "nd_delivery"))
        worker.start()
        try:
            with worker.transaction() as tx:
                tx.refresh_health()
        finally:
            worker.close()
        text = (await client.get(url, headers=headers)).raise_for_status().text
        assert "netdoctor_queue_pending 2.0" in text
        assert "netdoctor_queue_failed 1.0" in text
        assert "netdoctor_worker_last_success_seconds 0.0" not in text
        assert (
            float(
                next(
                    row.split()[1]
                    for row in text.splitlines()
                    if row.startswith("netdoctor_queue_oldest_seconds ")
                )
            )
            >= 80
        )
        assert all(k not in text for k in ("north", "south", "PRIVATE-22", "unreported-line"))
