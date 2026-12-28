import json
import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

from common.files import private
from server.domain import Role
from server.lifecycle import access, export_cases, issue_staff, retire
from tests.test_accounting import apply, pair

pytestmark = pytest.mark.anyio


def run(api, key: Path, *args):
    return subprocess.run(
        [sys.executable, "-m", "server.manage", *args],
        env={**os.environ, "ND_DATABASE_URL": api.dsn, "ND_VAULT_FILE": str(key)},
        check=True,
        capture_output=True,
        timeout=15,
    ).stdout


async def test_rotation_invalidates_sessions_and_grants_but_rolls_back_on_existing_file(
    api, tmp_path
):
    old = await api.login()
    case = await api.case(old)
    unsent = await api.report(old, case)
    key = tmp_path / "master"
    private(key, api.key)
    destination = tmp_path / "entry"
    issued = run(
        api, key, "renew-staff", "--org", "north", "--login", "agent", "--out", destination
    )
    new = json.loads(destination.read_text())["agent"]
    assert new["credential"].encode() not in issued
    assert destination.stat().st_mode & 0o077 == 0
    assert (await api.http.get("cases", headers=old)).status_code == 401
    assert (await api.http.post("sessions", json=api.credentials())).status_code == 401
    assert (await api.send(unsent)).status_code == 410
    api.auth["north"]["agent"] = new
    valid = await api.login()
    with pytest.raises(FileExistsError):
        issue_staff(api.dsn, api.vault, "north", "agent", destination, None)
    assert (await api.http.get("cases/" + case, headers=valid)).status_code == 200
    assert (await api.login())["Authorization"]
    issue_staff(api.dsn, api.vault, "north", "extra", tmp_path / "more", Role.AGENT)
    api.auth["north"]["extra"] = json.loads((tmp_path / "more").read_text())["extra"]
    assert (
        await api.http.get("cases/" + case, headers=await api.login("extra"))
    ).status_code == 404
    assert api.query("SELECT count(*) FROM audit_events WHERE kind='staff.rotated'") == [(1,)]


async def test_fence_resume_and_disabled_tenant_do_not_restore_old_access(api):
    first = await api.login()
    case = await api.case(first)
    pending = await api.report(first, case)
    assert access(api.dsn, "north", "fence") == {"grants": 1, "sessions": 1}
    assert (await api.send(pending)).status_code == 410
    assert (await api.http.get("cases", headers=first)).status_code == 401
    active = await api.login()
    _, proof = await pair(api, active, case)
    assert (await apply(api, active, case, **proof)).status_code == 201
    assert len(api.query("SELECT receipt_id FROM label_evidence")) == 1
    assert access(api.dsn, "north", "suspend")["sessions"] == 1
    assert not api.query("SELECT receipt_id FROM label_evidence")
    assert (await api.http.post("sessions", json=api.credentials())).status_code == 401
    access(api.dsn, "north", "resume")
    assert (await api.http.get("cases", headers=active)).status_code == 401
    assert (await api.http.get("cases/" + case, headers=await api.login())).status_code == 200
    with pytest.raises(ValueError):
        access(api.dsn, "north", "resume")


async def test_suspended_service_still_honors_the_original_erasure_key(api):
    agent = await api.login()
    case = await api.case(agent)
    body = await api.report(agent, case, True)
    receipt = (await api.send(body)).raise_for_status().json()
    path = "reports/" + receipt["id"]
    key = {"Authorization": "Bearer " + body["revoke_key"]}
    access(api.dsn, "north", "suspend")
    assert (await api.http.get("cases/" + case, headers=agent)).status_code == 401
    assert (await api.http.delete(path, headers=agent)).status_code == 404
    assert api.query("SELECT count(*) FROM report_bodies") == [(1,)]
    for _ in range(2):
        assert (await api.http.delete(path, headers=key)).status_code == 204
    assert api.query("SELECT count(*) FROM report_bodies") == [(0,)]
    access(api.dsn, "north", "resume")
    assert (await api.send(body)).status_code == 410
    current = await api.login()
    assert (await api.http.get("cases/" + case, headers=current)).json()["reports"] == []


async def test_export_is_scoped_and_retirement_keeps_only_financial_totals_and_audit(api, tmp_path):
    with psycopg.connect(api.dsn) as conn:
        conn.execute(
            "UPDATE organizations SET monthly_cap=1,line_minor=170,setup_minor=1000 WHERE slug='north'"
        )
    north = await api.login()
    south = await api.login(org="south")
    await api.case(south, "S-PRIVATE", "other-organization")
    one = await api.case(north, "A-1", "first-circuit")
    _, proof = await pair(api, north, one)
    assert (await apply(api, north, one, **proof)).status_code == 201
    two = await api.case(north, "A-2", "second-circuit")
    assert (await api.send(await api.report(north, two))).status_code == 200
    destination = tmp_path / "book"
    counts = export_cases(api.dsn, "north", destination)
    assert counts == {"cases": 2, "contracts": 1, "active_lines": 2, "case_events": 1}
    text = destination.read_text()
    assert "first-circuit" in text
    assert all(
        term not in text
        for term in (
            "S-PRIVATE",
            "other-organization",
            "credential",
            "ciphertext",
            "revoke_key",
            "summary",
        )
    )
    assert destination.stat().st_mode & 0o077 == 0
    assert json.loads(text.splitlines()[-1]) == {"counts": counts}
    with pytest.raises(FileExistsError):
        export_cases(api.dsn, "north", destination)
    assert destination.read_text() == text
    with pytest.raises(ValueError):
        retire(api.dsn, "north", "north")
    access(api.dsn, "north", "suspend")
    with pytest.raises(ValueError):
        retire(api.dsn, "north", "south")
    retire(api.dsn, "north", "north")
    with pytest.raises(ValueError):
        access(api.dsn, "north", "resume")
    assert api.query("SELECT active,billable,total_minor FROM retired_periods") == [(2, 1, 1170)]
    assert api.query("SELECT reference FROM cases") == [("S-PRIVATE",)]
    assert not api.query("SELECT id FROM receipts")
    assert not api.query("SELECT receipt_id FROM report_bodies")
    assert not api.query("SELECT line FROM service_events")
    final = tmp_path / "last"
    assert export_cases(api.dsn, "north", final) == {"retired_periods": 1}
    assert "first-circuit" not in final.read_text()
    assert (await api.http.get("cases", headers=south)).status_code == 200
    assert api.query("SELECT count(*) FROM audit_events WHERE kind='organization.retired'") == [
        (1,)
    ]


async def test_pending_delivery_blocks_final_retirement(api):
    with psycopg.connect(api.dsn) as conn:
        conn.execute("UPDATE organizations SET integration=true WHERE slug='north'")
    await api.case(await api.login())
    assert len(api.query("SELECT id FROM dispatch")) == 1
    access(api.dsn, "north", "suspend")
    with pytest.raises(ValueError, match="очередь"):
        retire(api.dsn, "north", "north")
    assert len(api.query("SELECT id FROM dispatch")) == 1
    assert not api.query("SELECT id FROM organizations WHERE retired_at IS NOT NULL")
