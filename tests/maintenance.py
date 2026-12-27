import json
from pathlib import Path
from unittest.mock import patch

import psycopg
import pytest
from cryptography.fernet import Fernet
from psycopg.conninfo import conninfo_to_dict

from common.files import private, secret
from deploy.company import SetupError
from deploy.company.database import cabinet, owner_dsn, pending, ready
from deploy.company.layout import ROOT, create, dsn
from deploy.company.maintenance import reissue, upgrade
from deploy.company.plan import USERS, Deployment
from server.adapters import Vault
from server.database import Database, apply_schema
from server.domain import Role
from server.lifecycle import onboard
from tests.test_company import DEMO


def key_checks(root: Path) -> None:
    access = cabinet(root, "api")
    vault = root / "cabinet" / "secrets" / "vault"
    key = secret(vault)
    real = Vault(key)
    for mode, slug in (("production", "north"), ("staging", None)):
        database = Database(
            access, organization=slug, proof=lambda org, mode=mode: real.binding(mode, org, "north")
        )
        try:
            with pytest.raises(RuntimeError):
                database.start()
        finally:
            database.close()
    try:
        vault.write_bytes(Fernet.generate_key())
        with pytest.raises(SetupError, match="соответствует"):
            ready(root)
        with pytest.raises(SetupError, match="соответствуют"):
            upgrade(root, root.parent / "owner-password", "north", apply=True)
    finally:
        vault.write_bytes(key)
    with psycopg.connect(access) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("UPDATE organizations SET key_binding=NULL")
    assert ready(root)["api"] == "nd_api"
    owner = root.parent / "owner-password"
    old = root / "first-entry.json"
    backup = root / "original"
    with pytest.raises(FileExistsError):
        reissue(root, owner, "north", old)
    with pytest.raises(SetupError):
        reissue(root, owner, "north", root / "cabinet" / "file")
    old.rename(backup)
    reissue(root, owner, "north", old)
    assert json.loads(backup.read_bytes())["code"] != json.loads(old.read_bytes())["code"]


def historical(source: Path, materials: Path, latest: Path) -> None:
    current = Deployment.load(source)
    base = source.parent
    root = base / "upgrade"
    owner = base / "owner-password"
    plan = current.model_copy(
        update={"database": current.database.model_copy(update={"name": "netdoctor_legacy"})}
    )
    config = base / "legacy.json"
    private(config, plan.model_dump_json().encode())
    create(config, materials, root)
    folder = root / "cabinet" / "secrets"
    for purpose in USERS:
        password = conninfo_to_dict(cabinet(latest, purpose))["password"]
        (folder / (purpose + "-db")).write_bytes(
            dsn(plan, getattr(plan.database, purpose), password).encode()
        )
    access = owner_dsn(root, plan, owner, "north")
    with psycopg.connect(access) as conn:
        assert apply_schema(conn, through="011_client.sql")[-1] == "011_client.sql"
        conn.execute((ROOT / "roles.sql").read_text())
    key = secret(folder / "vault")
    onboard(access, Vault(key), "north", {"old_admin": Role.ADMIN}, base / "old-employee")
    with psycopg.connect(access) as conn:
        conn.execute(
            "INSERT INTO company_profiles(org,revision,profile) SELECT id,1,%s::jsonb FROM organizations",
            (json.dumps(DEMO),),
        )
        before = conn.execute("SELECT id,credential,factor FROM staff").fetchall()
        org = conn.execute("SELECT id FROM organizations").fetchone()[0]
        expected = pending(conn)
        assert expected[:2] == ["012_monthly.sql", "013_binding.sql"]
    preview = upgrade(root, owner, "north")
    assert (
        preview["mode"] == "preview"
        and preview["migrations"] == expected
        and preview["binding_required"]
    )
    with pytest.raises(SetupError):
        upgrade(root, owner, "incorrect", apply=True)
    try:
        (folder / "vault").write_bytes(Fernet.generate_key())
        with pytest.raises(SetupError, match="Ключ не соответствует"):
            upgrade(root, owner, "north", apply=True)
    finally:
        (folder / "vault").write_bytes(key)
    with (
        patch("deploy.company.maintenance.bind", side_effect=RuntimeError("test-rollback")),
        pytest.raises(RuntimeError, match="test-rollback"),
    ):
        upgrade(root, owner, "north", apply=True)
    with psycopg.connect(access) as conn:
        assert pending(conn) == expected
        assert conn.execute("SELECT to_regclass('public.case_month')").fetchone() == (None,)
        assert not conn.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_name='organizations' AND column_name='key_binding'"
        ).fetchall()
        assert conn.execute("SELECT id,credential,factor FROM staff").fetchall() == before
    updated = upgrade(root, owner, "north", apply=True)
    assert updated["migrations"] == expected and updated["binding_created"]
    repeated = upgrade(root, owner, "north", apply=True)
    assert not repeated["migrations"] and not repeated["binding_created"]
    assert ready(root) == {"api": "nd_api", "worker": "nd_delivery"}
    with psycopg.connect(access) as conn:
        assert not pending(conn)
        assert conn.execute("SELECT id,credential,factor FROM staff").fetchall() == before
        assert conn.execute("SELECT org,revision,profile FROM company_profiles").fetchall() == [
            (org, 1, DEMO)
        ]
        assert conn.execute(
            "SELECT count(*) FROM audit_events WHERE kind='organization.upgraded'"
        ).fetchone() == (1,)
    with pytest.raises(SetupError, match="только до активации"):
        reissue(root, owner, "north", root / "first-entry.json")
    assert not (root / "first-entry.json").exists()
