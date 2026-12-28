import asyncio
from threading import Event

import httpx
import psycopg
import pytest

from common.site import Site
from server.app import create
from tests.api_helpers import restricted
from tests.test_company import CONFIG
from tests.test_template import ROUTE, proposal, snapshot


@pytest.mark.anyio
async def test_public_profile_and_terms_are_one_snapshot(api, monkeypatch):
    user = await api.login("admin", factor=True)
    current = await snapshot(api, user)
    change = proposal(current, grant_seconds=123, report_days=7)
    change["confirm_shorter_retention"] = True
    app = create(restricted(api.dsn), api.key, lambda: api.now, site=Site.model_validate(CONFIG))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=CONFIG["service"]
        ) as client,
    ):
        old = (await client.get("/install/company.json")).raise_for_status().json()
        selected, resume = Event(), Event()
        execute = psycopg.Cursor.execute

        def pause(cursor, query, *args, **kwargs):
            result = execute(cursor, query, *args, **kwargs)
            if isinstance(query, str) and "grant_seconds" in query and not selected.is_set():
                selected.set()
                assert resume.wait(8)
            return result

        with monkeypatch.context() as patch:
            patch.setattr(psycopg.Cursor, "execute", pause)
            pending = asyncio.create_task(client.get("/install/company.json"))
            try:
                assert await asyncio.to_thread(selected.wait, 6)
                update = await api.http.put(ROUTE, json=change, headers=user)
                update.raise_for_status()
            finally:
                resume.set()
            observed = (await pending).raise_for_status().json()
        new = (await client.get("/install/company.json")).raise_for_status().json()
        assert old["revision"] == 0 and old["grant_seconds"] == 600
        assert new["revision"] == 1 and new["grant_seconds"] == 123
        assert old["report_days"] == 14 and new["report_days"] == 7
        assert observed in (old, new), (
            observed["revision"],
            observed["grant_seconds"],
            observed["report_days"],
        )
