from dataclasses import replace
from hashlib import sha256
from uuid import UUID, uuid4

import psycopg
import pytest
from cryptography.fernet import Fernet

from deploy.company import SetupError, privacy
from deploy.company.privacy import Scope, reconcile, snapshot
from server.adapters import Vault
from server.lifecycle import access

pytestmark = pytest.mark.anyio


def scope(api, name="north"):
    org = api.query("SELECT id FROM organizations WHERE slug=%s", (name,))[0][0]
    return Scope(org, name, "staging", api.vault)


def capture(api, ref, dest):
    with psycopg.connect(api.dsn) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        return snapshot(conn, ref, dest)


def compare(api, ref, source, digest, apply=False):
    with psycopg.connect(api.dsn) as conn:
        return reconcile(conn, ref, source, digest, apply=apply)["changes"]


async def receipts(api, count, name="north"):
    auth = await api.login(org=name)
    case = await api.case(auth)
    result = []
    for _ in range(count):
        payload = await api.report(auth, case, True)
        answer = (await api.send(payload)).raise_for_status().json()
        result.append(UUID(answer["id"]))
    return result


async def test_file_bound_to_key_environment_org_and_installation(api, tmp_path):
    ref = scope(api)
    target = tmp_path / "rights"
    with pytest.raises(SetupError, match="единый"), psycopg.connect(api.dsn) as conn:
        snapshot(conn, ref, target)
    info = capture(api, ref, target)
    assert info["receipts"] == 0 and info["format"] == "privacy.v1"
    assert sha256(target.read_bytes()).hexdigest() == info["sha256"]
    assert target.stat().st_mode & 0o077 == 0
    with pytest.raises(FileExistsError):
        capture(api, ref, target)
    with pytest.raises(SetupError, match="приостановите"):
        compare(api, ref, target, info["sha256"], True)
    access(api.dsn, "north", "suspend")
    access(api.dsn, "south", "suspend")
    for other in (
        scope(api, "south"),
        replace(ref, environment="production"),
        replace(ref, vault=Vault(Fernet.generate_key())),
    ):
        with pytest.raises(SetupError):
            compare(api, other, target, info["sha256"], True)
    raw = target.read_bytes()
    for field in ({"installation": str(uuid4())}, {"organization": "another"}):
        doc = api.vault.open(raw.strip())
        doc["manifest"].update(field)
        with pytest.raises(SetupError, match="установке"):
            privacy.unpack(ref, api.vault.seal(doc) + b"\n")
    for broken in (b"", raw[:-1], raw[:10] + b"?" + raw[11:], raw + raw):
        target.write_bytes(broken)
        with pytest.raises(SetupError):
            compare(api, ref, target, sha256(broken).hexdigest(), True)
    target.write_bytes(raw)
    with pytest.raises(SetupError, match="суммой"):
        compare(api, ref, target, "0" * 64, True)
    link = tmp_path / "wrong"
    link.symlink_to(target)
    with pytest.raises(ValueError):
        compare(api, ref, link, info["sha256"])
    assert not any(compare(api, ref, target, info["sha256"], True).values())


async def test_missing_receipt_blocks_changes(api, tmp_path):
    ref = scope(api)
    target = tmp_path / "early"
    digest = capture(api, ref, target)["sha256"]
    await receipts(api, 1)
    access(api.dsn, "north", "suspend")
    assert compare(api, ref, target, digest)["unresolved"] == 1
    with pytest.raises(SetupError, match="без подтверждения"):
        compare(api, ref, target, digest, True)
    assert api.query("SELECT count(*) FROM report_bodies WHERE training") == [(1,)]
    assert not api.query("SELECT 1 FROM audit_events WHERE kind='privacy.reconciled'")


async def test_pages_cannot_be_swapped_truncated_or_mixed(api, tmp_path, monkeypatch):
    monkeypatch.setattr(privacy, "BATCH", 2)
    ref = scope(api)
    first, second = tmp_path / "first", tmp_path / "second"
    ids = await receipts(api, 4)
    one = capture(api, ref, first)
    two = capture(api, ref, second)
    assert one["sha256"] != two["sha256"]
    assert one["receipts"] == two["receipts"] == 4
    a, b = first.read_bytes().splitlines(keepends=True)
    _, c = second.read_bytes().splitlines(keepends=True)
    assert all(str(item).encode() not in a + b for item in ids)
    assert all(word not in a + b for word in (b"north", b"LN-test", b"receipt"))
    page = privacy.unpack(ref, a)
    assert len(page.rows) == 2 and len(page.rows[0]) == 6
    access(api.dsn, "north", "suspend")
    for body in (b + a, a + c, a, a + a, a + b + b):
        first.write_bytes(body)
        with pytest.raises(SetupError):
            compare(api, ref, first, sha256(body).hexdigest(), True)
    assert compare(api, ref, second, two["sha256"], True)["matched"] == 4
    assert api.query("SELECT enabled FROM organizations WHERE slug='north'") == [(False,)]


async def test_only_tighten_rights_and_rollback_on_failure(api, tmp_path):
    ref = scope(api)
    short, denied, withdrawn, erased, existing = await receipts(api, 5)
    another = (await receipts(api, 1, "south"))[0]
    before = api.query("SELECT org,period,line FROM active_lines ORDER BY org")
    older, newer = tmp_path / "older", tmp_path / "newer"
    initial = capture(api, ref, older)
    with psycopg.connect(api.dsn) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        conn.execute(
            "UPDATE receipts SET expires_at=received_at+interval '1 day' WHERE id=%s", (short,)
        )
        conn.execute("UPDATE report_bodies SET training=false WHERE receipt_id=%s", (denied,))
        conn.execute(
            "UPDATE receipts SET revoked_at=now() WHERE id IN (%s,%s)", (withdrawn, erased)
        )
        conn.execute("UPDATE receipts SET erased_at=now() WHERE id=%s", (erased,))
        conn.execute("DELETE FROM report_bodies WHERE receipt_id=%s", (erased,))
        current = snapshot(conn, ref, newer)
        conn.rollback()
    access(api.dsn, "north", "suspend")
    with psycopg.connect(api.dsn) as conn:
        conn.execute(
            "UPDATE receipts SET revoked_at=now(),erased_at=now() WHERE id=%s", (existing,)
        )
        conn.execute("DELETE FROM report_bodies WHERE receipt_id=%s", (existing,))
        conn.execute("DELETE FROM observations WHERE receipt_id=%s", (existing,))

    def state():
        return api.query(
            "SELECT r.id,r.expires_at-r.received_at=interval '1 day',r.revoked_at IS NOT NULL,"
            "r.erased_at IS NOT NULL,b.training,o.receipt_id IS NOT NULL "
            "FROM receipts r LEFT JOIN report_bodies b ON b.receipt_id=r.id "
            "LEFT JOIN observations o ON o.receipt_id=r.id ORDER BY r.id"
        )

    unchanged = state()
    digest = current["sha256"]
    expected = {
        "matched": 5,
        "unresolved": 0,
        "not_in_backup": 0,
        "shorten": 1,
        "revoke": 2,
        "erase": 1,
        "stop_training": 3,
    }
    assert compare(api, ref, newer, digest) == expected
    assert state() == unchanged
    with psycopg.connect(api.dsn) as conn:
        conn.execute(
            "ALTER TABLE audit_events ADD CONSTRAINT block CHECK(kind<>'privacy.reconciled')"
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        compare(api, ref, newer, digest, True)
    assert state() == unchanged
    with psycopg.connect(api.dsn) as conn:
        conn.execute("ALTER TABLE audit_events DROP CONSTRAINT block")
    assert compare(api, ref, newer, digest, True) == expected
    applied = state()
    assert (short, True, False, False, True, True) in applied
    assert (denied, False, False, False, False, True) in applied
    assert (withdrawn, False, True, False, False, False) in applied
    assert (erased, False, True, True, None, False) in applied
    assert (existing, False, True, True, None, False) in applied
    assert (another, False, False, False, True, True) in applied
    for target, doc in ((newer, current), (older, initial)):
        changes = compare(api, ref, target, doc["sha256"], True)
        assert changes.pop("matched") == 5 and not any(changes.values())
        assert state() == applied
    assert api.query("SELECT org,period,line FROM active_lines ORDER BY org") == before
    assert api.query("SELECT enabled FROM organizations WHERE slug='north'") == [(False,)]


async def test_multiple_pages_preserve_permission_and_count_absent_receipts(api, tmp_path):
    ref = scope(api)
    existing = (await receipts(api, 1))[0]
    with psycopg.connect(api.dsn) as db:
        db.execute(
            """
            WITH issued AS (
                INSERT INTO grants(id,org,case_id,prefix,digest,expires_at,consumed_at)
                SELECT gen_random_uuid(),org,case_id,gen_random_uuid()::text,digest,expires_at,now()
                FROM grants CROSS JOIN generate_series(1,1024)
                RETURNING id,org,case_id
            )
            INSERT INTO receipts(id,org,case_id,grant_id,session_id,operation,fingerprint,
                revoke_hash,received_at,expires_at)
            SELECT gen_random_uuid(),i.org,i.case_id,i.id,gen_random_uuid(),gen_random_uuid(),
                c.fingerprint,c.revoke_hash,c.received_at,c.expires_at
            FROM issued i JOIN receipts c ON (i.org,i.case_id)=(c.org,c.case_id)
            WHERE c.id=%s""",
            (existing,),
        )
    target = tmp_path / "multi"
    info = capture(api, ref, target)
    assert info["receipts"] == 1025 and len(target.read_bytes().splitlines()) == 3
    with psycopg.connect(api.dsn) as db:
        db.execute(
            "DELETE FROM receipts WHERE id IN (SELECT id FROM receipts WHERE id<>%s LIMIT 2)",
            (existing,),
        )
    access(api.dsn, "north", "suspend")
    counts = compare(api, ref, target, info["sha256"], True)
    assert counts.pop("matched") == 1023 and counts.pop("not_in_backup") == 2
    assert not any(counts.values())
    assert api.query("SELECT count(*) FROM receipts") == [(1023,)]
    assert api.query("SELECT training FROM report_bodies WHERE receipt_id=%s", (existing,)) == [
        (True,)
    ]
