import time
from pathlib import Path
from uuid import UUID

import psycopg
from cryptography.fernet import InvalidToken

from common.files import secret
from server.adapters import Vault
from server.database import apply_schema
from server.lifecycle import invite_owner
from server.repository import Queries

from . import SetupError
from .database import bind, matches, owner_dsn, pending, service_access, verify_owner
from .layout import ROOT, check
from .plan import Deployment


def previous_key(conn: psycopg.Connection, root: Path, org: UUID) -> None:
    row = conn.execute(
        "SELECT factor FROM staff WHERE org=%s AND enabled ORDER BY id LIMIT 1", (org,)
    ).fetchone()
    if not row:
        raise SetupError("Завершите первый вход в предыдущей установке до её обновления")
    vault = Vault(secret(root / "cabinet" / "secrets" / "vault"))
    try:
        if not vault.open(row[0]).get("factor"):
            raise SetupError("Нет подтверждения ключа в действующей установке")
    except InvalidToken:
        raise SetupError("Ключ не соответствует действующей установке") from None


def verify_existing(
    conn: psycopg.Connection, root: Path, plan: Deployment, changes: list[str]
) -> tuple[UUID, bool]:
    current = conn.execute("SELECT id,slug,enabled FROM organizations").fetchall()
    if len(current) != 1 or current[0][1:] != (plan.site.organization, True):
        raise SetupError("Ожидалась единственная активная организация из плана")
    org = current[0][0]
    if "013_binding.sql" not in changes:
        record = conn.execute(
            "SELECT key_binding FROM organizations WHERE id=%s", (org,)
        ).fetchone()
        if record and record[0] is not None:
            if not matches(root, plan, org, record[0]):
                raise SetupError("Ключ хранилища или среда не соответствуют установке")
            return org, True
    previous_key(conn, root, org)
    return org, False


def upgrade(
    root: Path, owner_file: Path, confirm: str, *, apply: bool = False
) -> dict[str, object]:
    check(root)
    plan = Deployment.load(root / "plan.json")
    access = owner_dsn(root, plan, owner_file, confirm)
    service_access(root, plan, current=False)
    started = time.monotonic()
    with psycopg.connect(access) as conn:
        if not apply:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET LOCAL lock_timeout='5s'")
        conn.execute("SET LOCAL statement_timeout='5min'")
        verify_owner(conn, plan)
        if apply:
            conn.execute("SELECT pg_advisory_xact_lock(820714)")
            conn.execute("LOCK TABLE organizations IN SHARE ROW EXCLUSIVE MODE")
        changes = pending(conn)
        org, bound = verify_existing(conn, root, plan, changes)
        if apply and (changes or not bound):
            if apply_schema(conn) != changes:
                raise SetupError("Изменился состав миграций")
            conn.execute((ROOT / "roles.sql").read_text())
            if not bound:
                bind(conn, root, plan, org)
            Queries(conn).audit(org, None, "organization.upgraded", org)
            if pending(conn) or verify_existing(conn, root, plan, []) != (org, True):
                raise SetupError("После миграции не удалось подтвердить версию или ключ")
    if apply:
        service_access(root, plan, current=True)
    return {
        "mode": "applied" if apply else "preview",
        "migrations": changes,
        "binding_created": apply and not bound,
        "binding_required": not apply and not bound,
        "elapsed_ms": round((time.monotonic() - started) * 1000),
    }


def reissue(root: Path, owner_file: Path, confirm: str, destination: Path) -> None:
    check(root)
    plan = Deployment.load(root / "plan.json")
    access = owner_dsn(root, plan, owner_file, confirm)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError
    if (
        destination.resolve().is_relative_to(root.resolve())
        and destination.resolve().parent != root.resolve()
    ):
        raise SetupError("Храните приглашение отдельно от каталогов служб")
    service_access(root, plan, current=True)
    with psycopg.connect(access) as conn:
        conn.execute("SET LOCAL lock_timeout='5s'")
        conn.execute("SET LOCAL statement_timeout='15s'")
        verify_owner(conn, plan)
        conn.execute("SELECT pg_advisory_xact_lock(820714)")
        if pending(conn):
            raise SetupError("Обновите схему перед повторной выдачей")
        org, bound = verify_existing(conn, root, plan, [])
        if not bound or conn.execute("SELECT 1 FROM staff WHERE org=%s LIMIT 1", (org,)).fetchone():
            raise SetupError("Повтор первого приглашения доступен только до активации сотрудника")
        invite_owner(
            conn,
            Vault(secret(root / "cabinet" / "secrets" / "vault")),
            confirm,
            plan.administrator,
            destination,
        )
