import json
import os
import re
import secrets
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg import sql

from common.files import private

from .adapters import Vault
from .domain import Role, charge
from .repository import Queries

Connection = psycopg.Connection[tuple[Any, ...]]
Source = str | Connection
COLUMNS = {
    "cases": "id,reference,line,status,version,arm,opened_at,finished_at",
    "case_events": "case_id,version,occurred_at,received_at,decision,line_result,resolution,evidence,customer_confirmed,verified,minutes,visit,total_minor",
    "contracts": "period,cap,setup_minor,line_minor",
    "active_lines": "period,line,first_service",
    "retired_periods": "period,active,billable,total_minor",
}
PURGE_ORDER = (
    "company_profiles",
    "invitations",
    "review_permits",
    "incident_scope",
    "incidents",
    "observations",
    "dispatch",
    "case_events",
    "receipts",
    "grants",
    "service_events",
    "contracts",
    "pilot_assignments",
    "cases",
    "sessions",
    "staff",
)


@contextmanager
def transaction(source: Source) -> Iterator[Connection]:
    if isinstance(source, str):
        with psycopg.connect(source, connect_timeout=5) as conn:
            yield conn
    else:
        if (
            source.autocommit
            or source.info.transaction_status != psycopg.pq.TransactionStatus.INTRANS
        ):
            raise ValueError("Нужна открытая транзакция владельца")
        yield source


@contextmanager
def locked(dsn: Source, slug: str) -> Iterator[tuple[Connection, UUID, bool]]:
    with transaction(dsn) as conn:
        conn.execute("SET LOCAL lock_timeout='5s'")
        conn.execute("SET LOCAL statement_timeout='60s'")
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        row = conn.execute(
            "SELECT id,enabled FROM organizations WHERE slug=%s AND retired_at IS NULL FOR UPDATE",
            (slug,),
        ).fetchone()
        if not row:
            raise ValueError("Нет действующего договора с таким кодом")
        Queries(conn).tenant(row[0])
        yield conn, row[0], row[1]


def bootstrap(dsn: str, vault: Vault, slug: str, login: str, destination: Path) -> None:
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        invite_owner(conn, vault, slug, login, destination)


def invite_owner(
    conn: psycopg.Connection, vault: Vault, slug: str, login: str, destination: Path
) -> None:
    if not all(re.fullmatch(r"[a-z0-9_-]{2,40}", value) for value in (slug, login)):
        raise ValueError("Нужны код компании и логин первого администратора")
    conn.execute("SET LOCAL lock_timeout='5s'")
    conn.execute(
        "INSERT INTO organizations(id,slug,require_otp) VALUES(%s,%s,true) ON CONFLICT(slug) DO NOTHING",
        (uuid4(), slug),
    )
    row = conn.execute(
        "SELECT id FROM organizations WHERE slug=%s AND enabled FOR UPDATE", (slug,)
    ).fetchone()
    if not row or conn.execute("SELECT 1 FROM staff WHERE org=%s LIMIT 1", (row[0],)).fetchone():
        raise ValueError("Первый вход возможен лишь для активной организации без сотрудников")
    org = row[0]
    code = secrets.token_urlsafe(32)
    invite = uuid4()
    conn.execute("DELETE FROM invitations WHERE org=%s", (org,))
    created = conn.execute(
        "INSERT INTO invitations(org,id,login,role,nodes,digest,issued_at,expires_at) "
        "VALUES(%s,%s,%s,'admin',ARRAY['alpha','beta'],%s,now(),now()+interval '24 hours') "
        "RETURNING expires_at",
        (org, invite, login, vault.digest("invitation", code)),
    ).fetchone()
    if not created:
        raise RuntimeError("Приглашение не выпущено")
    Queries(conn).audit(org, None, "organization.bootstrap", invite)
    private(
        destination,
        json.dumps(
            {
                "organization": slug,
                "login": login,
                "code": code,
                "expires": created[0].isoformat(),
            },
            indent=2,
        ).encode(),
    )


def provision(
    conn: Connection, org: UUID, vault: Vault, slug: str, login: str, role: Role | None
) -> dict[str, str]:
    if not re.fullmatch(r"[a-z0-9_-]{2,40}", login):
        raise ValueError("Недопустимый логин")
    raw, digest, factor = vault.create_staff(login)
    if role:
        user = uuid4()
        conn.execute(
            "INSERT INTO staff(org,id,role,login,credential,factor) VALUES(%s,%s,%s,%s,%s,%s)",
            (org, user, role.value, login, digest, factor),
        )
        event = "staff.created"
    else:
        row = conn.execute(
            "UPDATE staff SET credential=%s,factor=%s,revision=revision+1,last_step=-1 "
            "WHERE org=%s AND login=%s AND enabled RETURNING id,role",
            (digest, factor, org, login),
        ).fetchone()
        if not row:
            raise ValueError("Нет активного сотрудника с таким логином")
        user, role = row[0], Role(row[1])
        conn.execute(
            "UPDATE sessions SET revoked_at=now() WHERE org=%s AND staff_id=%s AND revoked_at IS NULL",
            (org, user),
        )
        conn.execute(
            "UPDATE grants g SET revoked_at=now() FROM cases c WHERE (c.org,c.id)=(g.org,g.case_id) "
            "AND c.org=%s AND c.owner_id=%s AND g.consumed_at IS NULL AND g.revoked_at IS NULL",
            (org, user),
        )
        conn.execute("DELETE FROM invitations WHERE org=%s AND issuer=%s", (org, user))
        event = "staff.rotated"
    Queries(conn).audit(org, None, event, user)
    return {**raw, "organization": slug, "role": role.value}


def onboard(
    dsn: str, vault: Vault, organization: str, users: dict[str, Role], destination: Path
) -> None:
    if not re.fullmatch(r"[a-z0-9_-]{2,40}", organization) or not users:
        raise ValueError("Нужны код организации и роли сотрудников")
    org = uuid4()
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        conn.execute("INSERT INTO organizations(id,slug) VALUES(%s,%s)", (org, organization))
        data = Queries(conn)
        data.audit(org, None, "organization.created", org)
        credentials = {
            login: provision(conn, org, vault, organization, login, role)
            for login, role in users.items()
        }
        private(destination, json.dumps(credentials, indent=2).encode())


def issue_staff(
    dsn: Source, vault: Vault, slug: str, login: str, destination: Path, role: Role | None
) -> None:
    with locked(dsn, slug) as (conn, org, enabled):
        if not enabled:
            raise ValueError("Обслуживание приостановлено")
        conn.execute("DELETE FROM invitations WHERE org=%s AND login=%s", (org, login))
        account = provision(conn, org, vault, slug, login, role)
        private(destination, json.dumps({login: account}, indent=2).encode())


def access(dsn: Source, slug: str, action: str) -> dict[str, int]:
    if action not in {"fence", "suspend", "resume"}:
        raise ValueError("Неизвестная операция")
    with locked(dsn, slug) as (conn, org, enabled):
        if action == "resume" and enabled:
            raise ValueError("Организация уже активна")
        changed = {}
        for table, condition in (("sessions", ""), ("grants", " AND consumed_at IS NULL")):
            query = sql.SQL(
                "UPDATE {} SET revoked_at=now() WHERE org=%s AND revoked_at IS NULL" + condition
            )
            changed[table] = conn.execute(query.format(sql.Identifier(table)), (org,)).rowcount
        if action in {"suspend", "fence"}:
            conn.execute("DELETE FROM invitations WHERE org=%s", (org,))
            conn.execute("DELETE FROM review_permits WHERE org=%s", (org,))
        if action != "fence":
            conn.execute(
                "UPDATE organizations SET enabled=%s,integration=false,revision=revision+1 WHERE id=%s",
                (action == "resume", org),
            )
        Queries(conn).audit(org, None, "organization." + action, org)
        return changed


def records(
    conn: Connection,
    org: UUID,
    retired: bool,
    header: dict[str, Any],
    consume: Callable[[bytes], Any],
) -> dict[str, int]:
    counts = {}
    consume((json.dumps(header) + "\n").encode())
    for name, columns in COLUMNS.items():
        if bool(retired) != (name == "retired_periods"):
            continue
        names = sql.SQL(",").join(sql.Identifier(col) for col in columns.split(","))
        statement = sql.SQL(
            "SELECT json_build_object('type',%s::text,'value',row_to_json(t))::text "
            "FROM (SELECT {} FROM {} WHERE org=%s ORDER BY 1,2) t"
        ).format(names, sql.Identifier(name))
        counts[name] = 0
        with conn.cursor(name="casebook") as cursor:
            cursor.execute(statement, (name, org))
            for item in cursor:
                consume(item[0].encode() + b"\n")
                counts[name] += 1
    consume((json.dumps({"counts": counts}) + "\n").encode())
    return counts


def export_cases(
    dsn: Source, slug: str, destination: Path, *, metadata: dict[str, Any] | None = None
) -> dict[str, int]:
    destination.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
    with (
        tempfile.NamedTemporaryFile(dir=destination.parent) as output,
        transaction(dsn) as conn,
    ):
        if isinstance(dsn, str):
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        elif conn.execute("SHOW transaction_isolation").fetchone() not in (
            ("repeatable read",),
            ("serializable",),
        ):
            raise ValueError("Нужен согласованный снимок выгрузки")
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        row = conn.execute(
            "SELECT id,retired_at FROM organizations WHERE slug=%s FOR SHARE", (slug,)
        ).fetchone()
        if not row:
            raise ValueError("Организация не найдена")
        org, retired = row
        data = Queries(conn)
        data.tenant(org)
        header = metadata or {"schema": "casebook.v1", "organization": slug}
        counts = records(conn, org, bool(retired), header, output.write)
        output.flush()
        os.fsync(output.fileno())
        data.audit(org, None, "organization.exported", org)
        os.link(output.name, destination)
    return counts


def retire(dsn: Source, slug: str, confirmation: str) -> None:
    if slug != confirmation:
        raise ValueError("Повторите точный код отключаемой организации")
    with locked(dsn, slug) as (conn, org, enabled):
        if enabled:
            raise ValueError("Сначала приостановите обслуживание")
        if conn.execute(
            "SELECT 1 FROM dispatch WHERE org=%s AND delivered_at IS NULL LIMIT 1", (org,)
        ).fetchone():
            raise ValueError("Перед прекращением обслуживания требуется сверить очередь заявок")
        periods = list(conn.execute("SELECT period FROM contracts WHERE org=%s", (org,)))
        data = Queries(conn)
        for (period,) in periods:
            bill = charge(data.invoice(org, period))
            conn.execute(
                "INSERT INTO retired_periods(org,period,active,billable,total_minor) VALUES(%s,%s,%s,%s,%s)",
                (
                    org,
                    period,
                    bill["active"],
                    bill["billable"],
                    bill["total_minor"],
                ),
            )
        for name in PURGE_ORDER:
            conn.execute(
                sql.SQL("DELETE FROM {} WHERE org=%s").format(sql.Identifier(name)), (org,)
            )
        conn.execute(
            "UPDATE organizations SET retired_at=now(), revision=revision+1 WHERE id=%s", (org,)
        )
        data.audit(org, None, "organization.retired", org)
