import json
import subprocess
import sys
import time
from uuid import UUID, uuid4

import psycopg
import pyotp
import pytest
from cryptography.fernet import Fernet

from deploy.company import SetupError
from deploy.company.database import owner_dsn
from deploy.company.operations import operate
from deploy.company.plan import Deployment


def owner(root, action, *args):
    return json.loads(
        subprocess.check_output(
            [
                sys.executable,
                "-m",
                "deploy.company",
                action,
                "--root",
                root,
                "--owner-password-file",
                root.parent / "owner-password",
                "--confirm-org",
                "north",
                *args,
            ],
            timeout=40,
        )
    )


def rotate(root, http, previous):
    before = owner(root, "overview")
    org = before["before"]["installation"]
    assert before["totals"]["sessions"] == 1
    dest = root.parent / "private" / "replacement.json"
    args = ("--confirm-installation", org, "--out", dest, "--login", "owner")
    preview = owner(root, "renew-staff", *args)
    assert preview["mode"] == "preview" and preview["role"] == "admin"
    assert not dest.exists() and http.get("/api/v1/company").is_success
    result = owner(root, "renew-staff", *args, "--apply")
    assert result["mode"] == "applied"
    assert http.get("/api/v1/company").status_code == 401
    del http.headers["Authorization"]
    user = json.loads(dest.read_bytes())["owner"]
    assert dest.stat().st_mode & 0o077 == 0
    assert user["role"] == "admin"
    for field in ("credential", "factor"):
        assert user[field] != previous[field] and user[field] not in json.dumps(result)
    if time.time() % 30 > 28:
        time.sleep(2.1)

    def login(record):
        return http.post(
            "/api/v1/sessions",
            json={
                "organization": "north",
                "login": "owner",
                "credential": record["credential"],
                "otp": pyotp.TOTP(record["factor"]).now(),
            },
        )

    assert login(previous).status_code == 401
    token = login(user).raise_for_status().json()["token"]
    http.headers["Authorization"] = "Bearer " + token
    assert http.get("/api/v1/company").is_success
    closed = owner(root, "fence", "--confirm-installation", org, "--apply")
    assert closed["revoked"]["sessions"] == 1
    assert http.get("/api/v1/company").status_code == 401


def close(root):
    base = root.parent
    password = base / "owner-password"
    plan = Deployment.load(root / "plan.json")
    dsn = owner_dsn(root, plan, password, "north")
    initial = operate("overview", root, password, "north")
    org = UUID(initial["before"]["installation"])
    assert initial["before"]["state"] == "active"
    with pytest.raises(SetupError):
        operate("suspend", root, password, "other", installation=org, apply=True)
    with pytest.raises(SetupError):
        operate("suspend", root, password, "north", installation=uuid4(), apply=True)

    def call(action, **kwargs):
        return operate(action, root, password, "north", installation=org, **kwargs)

    vault = root / "cabinet" / "secrets" / "vault"
    key = vault.read_bytes()
    try:
        vault.write_bytes(Fernet.generate_key())
        with pytest.raises(SetupError):
            call("suspend", apply=True)
    finally:
        vault.write_bytes(key)
    assert call("overview") == initial
    with pytest.raises(SetupError):
        call("export", out=root / "cabinet" / "book")
    with pytest.raises(SetupError):
        call("renew-staff", login="unknown", out=base / "login", apply=True)
    with pytest.raises(SetupError):
        call("resume", apply=True)
    with psycopg.connect(dsn) as conn:
        conn.execute("INSERT INTO accounting_units(org,code,digits) VALUES(%s,'NDT',2)", (org,))
        conn.execute(
            "INSERT INTO cases(org,id,owner_id,reference,line,status,finished_at) "
            "SELECT org,%s,id,'QA-1','demo-one','closed',now() FROM staff",
            (uuid4(),),
        )
        conn.execute(
            "INSERT INTO contracts(org,period,cap,setup_minor,line_minor) VALUES(%s,'2026-03-01',100,15,20)",
            (org,),
        )
        conn.execute(
            "INSERT INTO dispatch(org,case_id,id,version,kind,occurred_at,ready_at) "
            "SELECT org,id,%s,1,'created',now(),now() FROM cases",
            (uuid4(),),
        )
    proof = base / "permissions.ndp"
    claim = ("--confirm-installation", str(org))
    info = owner(root, "export-privacy", *claim, "--out", proof)["privacy"]
    assert info["receipts"] == 0 and proof.stat().st_mode & 0o077 == 0
    with pytest.raises(SetupError, match="приостановите"):
        call("restore-privacy", privacy_file=proof, sha256=info["sha256"], apply=True)
    assert call("suspend")["mode"] == "preview"
    active = base / "before.jsonl"
    assert call("export", out=active)["counts"]["cases"] == 1
    with pytest.raises(SetupError):
        call("retire", casebook=active, apply=True)
    assert call("suspend", apply=True)["after"]["state"] == "suspended"
    options = (*claim, "--privacy-file", proof, "--sha256", info["sha256"])
    preview = owner(root, "restore-privacy", *options)
    assert preview["mode"] == "preview" and preview["privacy"]["changes"]["unresolved"] == 0
    outcome = owner(root, "restore-privacy", *options, "--apply")
    assert outcome["mode"] == "applied" and outcome["after"]["state"] == "suspended"
    totals = call("overview")["totals"]
    assert totals["pending_delivery"] == 1
    assert totals["privacy_exported_at"] and totals["privacy_reconciled_at"]
    with pytest.raises(SetupError, match="очереди"):
        call("retire", casebook=active, apply=True)
    assert call("resume", apply=True)["after"]["state"] == "active"
    with psycopg.connect(dsn) as conn:
        conn.execute("UPDATE dispatch SET delivered_at=now()")
    call("suspend", apply=True)
    with pytest.raises(SetupError, match="Выгрузка"):
        call("retire", casebook=active, apply=True)
    final = base / "private" / "final.jsonl"
    counts = call("export", out=final)["counts"]
    assert counts == {"cases": 1, "contracts": 1, "case_events": 0, "active_lines": 0}
    assert final.stat().st_mode & 0o077 == 0
    with pytest.raises(FileExistsError):
        call("export", out=final)
    original = final.read_bytes()
    head = json.loads(original.splitlines()[0])
    assert head["unit"] == {"code": "NDT", "digits": 2} and head["schema"] == "casebook.v2"
    assert head["state"] == "suspended" and head["installation"] == str(org)
    assert b"demo-one" in original and b"owner" not in original and b"credential" not in original
    for corrupt in (original[:-1], original.replace(b"QA-1", b"QA-2"), original + b"\n"):
        final.write_bytes(corrupt)
        with pytest.raises(SetupError, match="Выгрузка"):
            call("retire", casebook=final, apply=True)
    final.write_bytes(original)
    final.chmod(0o644)
    with pytest.raises(ValueError):
        call("retire", casebook=final, apply=True)
    final.chmod(0o600)
    assert call("retire", casebook=final)["mode"] == "preview"
    assert call("overview")["totals"]["cases"] == 1
    args = ("--confirm-installation", str(org), "--casebook", final, "--apply")
    assert owner(root, "retire", *args)["after"]["state"] == "retired"
    assert call("overview")["totals"]["enabled_staff"] == 0
    with pytest.raises(SetupError):
        call("resume", apply=True)
    aggregate = base / "totals.jsonl"
    assert call("export", out=aggregate)["counts"] == {"retired_periods": 1}
    assert b"demo-one" not in aggregate.read_bytes()
    with psycopg.connect(dsn) as conn:
        assert conn.execute(
            "SELECT kind FROM audit_events WHERE kind='organization.retired'"
        ).fetchall() == [("organization.retired",)]
