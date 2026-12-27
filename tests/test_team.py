import asyncio
import json
from datetime import timedelta
from uuid import uuid4

import psycopg
import pyotp
import pytest

from server.database import migrate
from server.lifecycle import access, bootstrap, issue_staff
from tests.api_helpers import Harness, isolated, restricted

INVITE = {"login": "operator", "role": "agent", "nodes": ["alpha"]}


async def invite(api, admin, **fields):
    reply = await api.http.post("invitations", headers=admin, json={**INVITE, **fields})
    assert reply.status_code == 201
    return reply.json()


def activation(api, entry):
    return {
        "organization": entry["organization"],
        "credential": entry["credential"],
        "otp": pyotp.TOTP(entry["factor"]).at(api.now),
    }


async def begin(api, item, org="north"):
    return await api.http.post(
        "enrollments/begin", json={"organization": org, "code": item["code"]}
    )


@pytest.mark.anyio
async def test_invite_once_no_access_before_totp(api):
    agent = await api.login()
    admin = await api.login("admin", factor=True)
    other = await api.login("admin", "south", factor=True)
    assert (await api.http.get("team", headers=agent)).status_code == 403
    assert (await api.http.post("invitations", headers=agent, json=INVITE)).status_code == 403
    for changes, status in (
        ({"login": "agent"}, 409),
        ({"nodes": ["alpha", "alpha"]}, 422),
        ({"login": "bad name"}, 422),
        ({"org": "south"}, 422),
    ):
        assert (
            await api.http.post("invitations", headers=admin, json={**INVITE, **changes})
        ).status_code == status
    item = await invite(api, admin)
    assert (await api.http.post("invitations", headers=admin, json=INVITE)).status_code == 409
    active = await api.http.get("team", headers=admin)
    upcoming = active.json()["invitations"]
    assert item["code"] not in active.text
    assert upcoming[0]["id"] == item["id"] and not upcoming[0]["claimed"]
    assert not (await api.http.get("team", headers=other)).json()["invitations"]
    assert (await api.http.delete("invitations/" + item["id"], headers=other)).status_code == 404
    assert (await begin(api, item, "south")).status_code == 410
    attempts = await asyncio.gather(begin(api, item), begin(api, item))
    assert sorted(x.status_code for x in attempts) == [200, 410]
    entry = next(x.json() for x in attempts if x.status_code == 200)
    assert entry["login"] == "operator"
    secret = activation(api, entry)
    details = await api.http.get("team", headers=admin)
    assert details.json()["invitations"][0]["claimed"]
    stored = api.query("SELECT digest,factor FROM invitations")
    for value in (entry["credential"], entry["factor"], item["code"]):
        assert value not in details.text and value not in str(stored)
    assert not api.query("SELECT 1 FROM staff WHERE login='operator'")
    bad = {**secret, "otp": str((int(secret["otp"]) + 1) % 1000000).zfill(6)}
    denied = await api.http.post("enrollments/activate", json=bad)
    assert denied.status_code == 401
    assert not api.query("SELECT 1 FROM staff WHERE login='operator'")
    finish = await asyncio.gather(
        *(api.http.post("enrollments/activate", json=secret) for _ in range(2))
    )
    assert sorted(x.status_code for x in finish) == [201, 410]
    session = next(x.json() for x in finish if x.status_code == 201)
    headers = {"Authorization": "Bearer " + session["token"]}
    assert session["role"] == "agent" and await api.case(headers)
    assert (await api.http.get("settings", headers=headers)).status_code == 403
    assert not (await api.http.get("team", headers=admin)).json()["invitations"]
    assert (await api.http.post("sessions", json={**secret, "login": "operator"})).json()[
        "error"
    ] == "invalid_factor"
    assert api.query("SELECT count(*) FROM audit_events WHERE kind='staff.activated'") == [(1,)]
    assert api.query("SELECT nodes FROM staff WHERE login='operator'") == [(["alpha"],)]


@pytest.mark.anyio
async def test_expiry_withdrawal_fence_and_issuer_rotation(api, tmp_path):
    admin = await api.login("admin", factor=True)
    item = await invite(api, admin)
    enrolled = (await begin(api, item)).json()
    assert (await api.http.delete("invitations/" + item["id"], headers=admin)).status_code == 204
    assert (
        await api.http.post("enrollments/activate", json=activation(api, enrolled))
    ).status_code == 410
    soon = await invite(api, admin)
    expires = await invite(api, admin, login="other")
    started = (await begin(api, soon)).json()
    api.now += timedelta(minutes=10)
    assert (
        await api.http.post("enrollments/activate", json=activation(api, started))
    ).status_code == 410
    assert (await api.http.post("invitations", headers=admin, json=INVITE)).status_code == 403
    api.now += timedelta(minutes=50)
    assert (await begin(api, expires)).status_code == 410
    assert not (await api.http.get("team", headers=admin)).json()["invitations"]
    admin = await api.login("admin", factor=True)
    item = await invite(api, admin)
    access(api.dsn, "north", "suspend")
    access(api.dsn, "north", "resume")
    assert (await begin(api, item)).status_code == 410
    api.now += timedelta(seconds=30)
    admin = await api.login("admin", factor=True)
    item = await invite(api, admin)
    issue_staff(api.dsn, api.vault, "north", "admin", tmp_path / "rotated", None)
    assert (await begin(api, item)).status_code == 410


@pytest.mark.anyio
async def test_step_replay_mfa_policy_and_session_expiry(api):
    north = await api.login()
    south = await api.login("agent", "south")
    admin = await api.login("admin", factor=True)
    start = (await api.http.get("team", headers=admin)).json()
    assert start["policy"] == {"require_otp": False, "revision": 1}
    change = {"require_otp": True, "revision": 1}
    assert (await api.http.put("team", headers=north, json=change)).status_code == 403
    assert (await api.http.put("team", headers=admin, json=change)).status_code == 200
    assert (await api.http.put("team", headers=admin, json=change)).status_code == 409
    assert (await api.http.get("cases", headers=north)).status_code == 401
    assert (await api.http.get("cases", headers=south)).status_code == 200
    assert (await api.http.post("sessions", json=api.credentials())).status_code == 401
    assert await api.login(factor=True)

    async def verify():
        payload = {"otp": api.credentials("admin", factor=True)["otp"]}
        return await api.http.post("sessions/confirm", headers=admin, json=payload)

    assert (await verify()).status_code == 403
    api.now += timedelta(minutes=5)
    assert (await api.http.post("invitations", headers=admin, json=INVITE)).status_code == 403
    both = await asyncio.gather(verify(), verify())
    assert sorted(r.status_code for r in both) == [200, 403]
    assert await invite(api, admin)
    api.now += timedelta(hours=7, minutes=54)
    result = (await verify()).json()
    api.now += timedelta(minutes=1)
    assert result["stepped_until"] == api.now.isoformat().replace("+00:00", "Z")
    assert (await verify()).status_code == 401


@pytest.mark.anyio
async def test_bootstrap_only_first_admin(api, tmp_path):
    out = tmp_path / "owner"
    bootstrap(api.dsn, api.vault, "brand", "first", out)
    first = json.loads(out.read_bytes())
    assert not (out.stat().st_mode & 0o077)
    assert set(first) == {"organization", "login", "code", "expires"}
    with pytest.raises(FileExistsError):
        bootstrap(api.dsn, api.vault, "brand", "first", out)
    second = tmp_path / "renew"
    bootstrap(api.dsn, api.vault, "brand", "first", second)
    assert (await begin(api, first, "brand")).status_code == 410
    item = json.loads(second.read_bytes())
    setup = (await begin(api, item, "brand")).json()
    session = (await api.http.post("enrollments/activate", json=activation(api, setup))).json()
    assert session["role"] == "admin"
    admin = {"Authorization": "Bearer " + session["token"]}
    team = (await api.http.get("team", headers=admin)).json()
    assert team["policy"]["require_otp"]
    with pytest.raises(ValueError):
        bootstrap(api.dsn, api.vault, "brand", "first", tmp_path / "unauthorized")
    assert (
        await api.http.post("sessions", json={**activation(api, setup), "login": "first"})
    ).status_code == 401
    api.now += timedelta(seconds=30)
    assert (
        await api.http.post("sessions", json={**activation(api, setup), "login": "first"})
    ).status_code == 201


@pytest.mark.anyio
async def test_database_permissions_and_second_factor_limit(api):
    admin = await api.login("admin", factor=True)
    item = await invite(api, admin)
    consumed = (await begin(api, item)).json()
    check = activation(api, consumed)
    for _ in range(5):
        fail = await api.http.post(
            "enrollments/activate",
            json={**check, "otp": "000000" if check["otp"] != "000000" else "111111"},
        )
        assert fail.status_code == 401
    assert (await api.http.post("enrollments/activate", json=check)).status_code == 429
    assert not api.query("SELECT 1 FROM staff WHERE login='operator'")
    with psycopg.connect(restricted(api.dsn)) as conn:
        if conn.execute("SELECT current_user").fetchone()[0] == "nd_api":
            assert not conn.execute("SELECT 1 FROM invitations").fetchone()
            for query in ("INSERT INTO staff DEFAULT VALUES", "SELECT purge_invitations()"):
                with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                    conn.execute(query)
            assert conn.execute(
                "SELECT activate_invitation(%s,%s,%s,now())", (uuid4(), uuid4(), bytes(32))
            ).fetchone() == (None,)


def test_upgrade_does_not_lock_out_existing_users(database, tmp_path):
    with isolated(database, through="009_company.sql") as old:
        api = Harness(old, tmp_path)
        assert migrate(old)[0] == "010_team.sql"
        assert api.query("SELECT count(*) FROM staff") == [(10,)]
        assert api.query("SELECT DISTINCT require_otp FROM organizations") == [(False,)]
