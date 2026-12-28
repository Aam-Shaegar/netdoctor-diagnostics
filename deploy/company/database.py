import hmac
from hashlib import sha256
from pathlib import Path
from uuid import UUID

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from common.files import secret
from server.adapters import Vault
from server.database import apply_schema
from server.lifecycle import invite_owner

from . import SetupError
from .layout import ROOT, check, dsn
from .plan import USERS, Deployment


def channel(conn: psycopg.Connection, account: str, plan: Deployment) -> None:
    if conn.info.server_version < 160000:
        raise SetupError("Для автоматической настройки требуется PostgreSQL 16+")
    row = conn.execute(
        "SELECT current_user,current_database(),current_schema(),ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()"
    ).fetchone()
    if row != (account, plan.database.name, "public", True):
        raise SetupError("База, роль, схема или защита соединения отличаются от плана")


def cabinet(root: Path, purpose: str) -> str:
    folder = root / "cabinet" / "secrets"
    return make_conninfo(
        secret(folder / (purpose + "-db")).decode(), sslrootcert=str((folder / "ca").resolve())
    )


def pending(conn: psycopg.Connection) -> list[str]:
    files = sorted((ROOT.parent / "server" / "migrations").glob("*.sql"))
    rows: dict[str, str] = dict(conn.execute("SELECT name,digest FROM schema_versions"))
    applied = {f.name: sha256(f.read_bytes()).hexdigest() for f in files[: len(rows)]}
    if not rows or rows != applied or "011_client.sql" not in rows:
        raise SetupError(
            "Нужна полная согласованная история схемы выделенной установки начиная с 011"
        )
    return [p.name for p in files[len(rows) :]]


def binding(root: Path, plan: Deployment, org: UUID) -> bytes:
    vault = Vault(secret(root / "cabinet" / "secrets" / "vault"))
    return vault.binding(plan.environment, org, plan.site.organization)


def matches(root: Path, plan: Deployment, org: UUID, stored: bytes) -> bool:
    return hmac.compare_digest(stored, binding(root, plan, org))


def bind(conn: psycopg.Connection, root: Path, plan: Deployment, org: UUID) -> None:
    row = conn.execute(
        "UPDATE organizations SET key_binding=%s WHERE id=%s AND slug=%s AND key_binding IS NULL RETURNING id",
        (binding(root, plan, org), org, plan.site.organization),
    ).fetchone()
    if not row:
        raise SetupError("Не удалось связать ключ с единственной организацией")


def ready(root: Path) -> dict[str, str]:
    check(root)
    return service_access(root, Deployment.load(root / "plan.json"), current=True)


def service_access(root: Path, plan: Deployment, *, current: bool) -> dict[str, str]:
    status = {}
    for purpose, group in USERS.items():
        name = getattr(plan.database, purpose)
        with psycopg.connect(cabinet(root, purpose)) as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SET LOCAL statement_timeout='5s'")
            channel(conn, name, plan)
            role = conn.execute(
                "SELECT rolcanlogin AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls) FROM pg_roles WHERE rolname=current_user"
            ).fetchone()
            memberships = list(
                conn.execute(
                    "SELECT pg_get_userbyid(roleid),inherit_option,admin_option,set_option FROM pg_auth_members WHERE member=current_user::regrole"
                )
            )
            permissions = conn.execute(
                "SELECT has_schema_privilege('public','CREATE'), has_table_privilege('public.schema_versions','SELECT'),has_table_privilege('public.staff','SELECT'),has_table_privilege('public.report_bodies','SELECT'),has_table_privilege('public.delivery_health','UPDATE'),has_table_privilege('public.audit_events','DELETE')"
            ).fetchone()
            api = purpose == "api"
            if (
                role != (True,)
                or memberships != [(group, True, False, False)]
                or permissions != (False, True, api, api, not api, False)
            ):
                raise SetupError("Проверьте разделение доступа служебных ролей")
            known = conn.execute("SELECT slug,enabled FROM organizations").fetchall()
            if known != [(plan.site.organization, True)]:
                raise SetupError("В выделенной базе нет ожидаемой активной организации")
            if current:
                if pending(conn):
                    raise SetupError("Версия схемы отличается от поставки")
                if api:
                    existing = conn.execute("SELECT id,key_binding FROM organizations").fetchone()
                    if (
                        not existing
                        or existing[1] is None
                        or not matches(root, plan, existing[0], existing[1])
                    ):
                        raise SetupError("Хранилище не соответствует установке")
            status[purpose] = group
    return status


def owner_dsn(root: Path, plan: Deployment, owner_file: Path, confirm: str) -> str:
    if confirm != plan.site.organization or owner_file.resolve().is_relative_to(root.resolve()):
        raise SetupError("Подтвердите код компании и храните пароль владельца вне комплекта")
    return dsn(
        plan,
        plan.database.owner,
        secret(owner_file).decode(),
        str((root / "cabinet" / "secrets" / "ca").resolve()),
    )


def verify_owner(conn: psycopg.Connection, plan: Deployment, *, provision: bool = False) -> None:
    channel(conn, plan.database.owner, plan)
    entry = conn.execute(
        "SELECT NOT (rolsuper OR rolreplication OR rolbypassrls) AND d.datdba=r.oid,rolcreaterole FROM pg_roles r JOIN pg_database d ON d.datname=current_database() WHERE r.rolname=current_user"
    ).fetchone()
    if not entry or not entry[0]:
        raise SetupError("Нужен владелец выделенной БД без суперправ, репликации и обхода RLS")
    if provision and not entry[1]:
        raise SetupError("Для первичной установки владельцу БД требуется CREATEROLE")


def fresh(conn: psycopg.Connection, plan: Deployment) -> None:
    verify_owner(conn, plan, provision=True)
    if conn.execute(
        "SELECT 1 FROM pg_class WHERE relnamespace='public'::regnamespace UNION ALL SELECT 1 FROM pg_proc WHERE pronamespace='public'::regnamespace LIMIT 1"
    ).fetchone():
        raise SetupError("Первичная установка работает только с пустой схемой public")
    reserved = [*USERS.values(), "nd_review", plan.database.api, plan.database.worker]
    if conn.execute("SELECT 1 FROM pg_roles WHERE rolname=ANY(%s) LIMIT 1", (reserved,)).fetchone():
        raise SetupError(
            "В кластере уже есть служебные роли. Используйте отдельный кластер или ручное обновление"
        )


def install(root: Path, owner_file: Path, confirm: str) -> list[str]:
    check(root)
    plan = Deployment.load(root / "plan.json")
    folder = root / "cabinet" / "secrets"
    dest = root / "first-entry.json"
    access = owner_dsn(root, plan, owner_file, confirm)
    if dest.exists() or dest.is_symlink():
        raise FileExistsError
    with psycopg.connect(access) as conn:
        conn.execute("SET LOCAL lock_timeout='5s'")
        conn.execute("SET LOCAL statement_timeout='60s'")
        conn.execute("SELECT pg_advisory_xact_lock(820714)")
        fresh(conn, plan)
        applied = apply_schema(conn)
        conn.execute((ROOT / "roles.sql").read_text())
        for purpose, group in USERS.items():
            name = getattr(plan.database, purpose)
            password = conninfo_to_dict(cabinet(root, purpose))["password"]
            if not isinstance(password, str):
                raise TypeError("Проверьте параметры доступа к базе")
            verifier = conn.pgconn.encrypt_password(
                password.encode(), name.encode(), b"scram-sha-256"
            ).decode()
            conn.execute(
                sql.SQL(
                    "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD {}"
                ).format(sql.Identifier(name), sql.Literal(verifier))
            )
            conn.execute(
                sql.SQL("GRANT {} TO {} WITH SET FALSE").format(
                    sql.Identifier(group), sql.Identifier(name)
                )
            )
        invite_owner(
            conn, Vault(secret(folder / "vault")), plan.site.organization, plan.administrator, dest
        )
        row = conn.execute("SELECT id FROM organizations WHERE slug=%s", (confirm,)).fetchone()
        if not row:
            raise SetupError("Не удалось создать выделенную организацию")
        bind(conn, root, plan, row[0])
    return applied
