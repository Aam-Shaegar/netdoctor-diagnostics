from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from common.files import restricted_file, secret
from server.adapters import Vault
from server.lifecycle import access, export_cases, issue_staff, records, retire
from server.repository import Queries

from . import SetupError
from .database import matches, owner_dsn, pending, verify_owner
from .layout import check
from .plan import Deployment
from .privacy import Scope, reconcile, snapshot

OPERATIONS = {
    "overview": "Состояние установки и объём данных",
    "renew-staff": "Заменить оба фактора доступа действующего сотрудника",
    "export": "Выгрузить обращения и расчёты одной установки",
    "export-privacy": "Сохранить зашифрованный снимок прав на отчёты",
    "restore-privacy": "Сверить права и применить ограничения после восстановления",
    "fence": "Закрыть старые доступы после восстановления",
    "suspend": "Приостановить обслуживание и обмен",
    "resume": "Возобновить обслуживание без включения обмена",
    "retire": "Завершить обслуживание после проверки финальной выгрузки",
}


@dataclass(frozen=True)
class Account:
    installation: UUID
    organization: str
    state: str
    revision: int
    unit: dict[str, Any] | None

    def header(self) -> dict[str, Any]:
        return {
            "schema": "casebook.v2",
            "organization": self.organization,
            "installation": str(self.installation),
            "state": self.state,
            "revision": self.revision,
            "unit": self.unit,
        }


def identify(conn: psycopg.Connection, root: Path, plan: Deployment, action: str) -> Account:
    verify_owner(conn, plan)
    if pending(conn):
        raise SetupError("Сначала проверьте версию схемы установки")
    if action in ("overview", "export", "export-privacy"):
        query = "SELECT id,slug,enabled,retired_at,key_binding,revision FROM organizations"
    else:
        query = (
            "SELECT id,slug,enabled,retired_at,key_binding,revision FROM organizations FOR UPDATE"
        )
    organizations = conn.execute(query).fetchall()
    if len(organizations) != 1 or organizations[0][1] != plan.site.organization:
        raise SetupError("База должна содержать одну организацию из текущего плана")
    org, slug, enabled, retired, stored, revision = organizations[0]
    if not stored or not matches(root, plan, org, stored):
        raise SetupError("Ключ и среда не соответствуют установке")
    Queries(conn).tenant(org)
    unit = conn.execute("SELECT code,digits FROM accounting_units WHERE org=%s", (org,)).fetchone()
    state = "retired" if retired else "active" if enabled else "suspended"
    return Account(
        org, slug, state, revision, {"code": unit[0], "digits": unit[1]} if unit else None
    )


def totals(conn: psycopg.Connection, account: Account) -> dict[str, Any]:
    with conn.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute(
            "SELECT (SELECT count(*) FROM staff WHERE org=o.id AND enabled) AS enabled_staff,"
            "(SELECT count(*) FROM sessions WHERE org=o.id AND revoked_at IS NULL AND expires_at>now()) AS sessions,"
            "(SELECT count(*) FROM cases WHERE org=o.id) AS cases,"
            "(SELECT count(*) FROM cases WHERE org=o.id AND status IN ('open','escalated')) AS open_cases,"
            "(SELECT count(*) FROM dispatch WHERE org=o.id AND delivered_at IS NULL) AS pending_delivery,"
            "(SELECT count(*) FROM receipts WHERE org=o.id) AS receipts,"
            "(SELECT count(*) FROM retired_periods WHERE org=o.id) AS closed_periods,"
            "(SELECT max(at)::text FROM audit_events WHERE org=o.id AND kind='privacy.exported') AS privacy_exported_at,"
            "(SELECT max(at)::text FROM audit_events WHERE org=o.id AND kind='privacy.reconciled') AS privacy_reconciled_at,"
            "o.integration FROM organizations o WHERE o.id=%s",
            (account.installation,),
        ).fetchone()
    if not row:
        raise SetupError("Состояние установки изменилось")
    return row


def verify_export(conn: psycopg.Connection, account: Account, source: Path) -> dict[str, int]:
    mismatch = SetupError("Выгрузка не соответствует состоянию приостановленной установки")
    with restricted_file(source) as stream:

        def compare(value: bytes) -> None:
            if stream.read(len(value)) != value:
                raise mismatch

        counts = records(conn, account.installation, False, account.header(), compare)
        if stream.read(1):
            raise mismatch
        return counts


def operate(
    action: str,
    root: Path,
    owner_file: Path,
    confirm: str,
    *,
    installation: UUID | None = None,
    apply: bool = False,
    out: Path | None = None,
    login: str | None = None,
    casebook: Path | None = None,
    privacy_file: Path | None = None,
    sha256: str | None = None,
) -> dict[str, Any]:
    if action not in OPERATIONS:
        raise SetupError("Нет такой операции обслуживания")
    if action in ("export", "export-privacy", "renew-staff"):
        if not out or out.resolve().is_relative_to(root.resolve()):
            raise SetupError(
                "Сохраните результат в отдельной закрытой папке вне комплекта площадок"
            )
        if out.exists() or out.is_symlink():
            raise FileExistsError
    check(root)
    plan = Deployment.load(root / "plan.json")
    dsn = owner_dsn(root, plan, owner_file, confirm)
    with psycopg.connect(dsn) as conn:
        if action in ("overview", "export", "export-privacy"):
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        if action == "overview":
            conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL lock_timeout='5s'")
        conn.execute("SET LOCAL statement_timeout='5min'")
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        if action not in ("overview", "export", "export-privacy"):
            conn.execute("SELECT pg_advisory_xact_lock(820714)")
        account = identify(conn, root, plan, action)
        if action != "overview" and installation != account.installation:
            raise SetupError("Сверьте идентификатор установки в overview")
        header = account.header()
        result = {"action": action, "environment": plan.environment, "before": header}
        if action == "overview":
            return {**result, "totals": totals(conn, account)}
        if action == "export" and out:
            counts = export_cases(conn, confirm, out, metadata=header)
            return {**result, "counts": counts}
        if account.state == "retired":
            raise SetupError(
                "После завершения обслуживания доступна только проверка и выгрузка агрегатов"
            )
        if action in ("export-privacy", "restore-privacy"):
            key = secret(root / "cabinet" / "secrets" / "vault")
            scope = Scope(account.installation, confirm, plan.environment, Vault(key))
            if action == "export-privacy" and out:
                return {**result, "privacy": snapshot(conn, scope, out)}
            if (
                not privacy_file
                or not sha256
                or privacy_file.resolve().is_relative_to(root.resolve())
            ):
                raise SetupError("Нужны файл прав вне комплекта и его исходная контрольная сумма")
            result["privacy"] = reconcile(conn, scope, privacy_file, sha256, apply=apply)
        elif action == "renew-staff" and out:
            if not login or account.state != "active":
                raise SetupError("Выберите действующего сотрудника активной организации")
            row = conn.execute(
                "SELECT role FROM staff WHERE org=%s AND login=%s AND enabled FOR UPDATE",
                (installation, login),
            ).fetchone()
            if not row:
                raise SetupError("Нет активного сотрудника с таким логином")
            result["role"] = row[0]
            if apply:
                key = secret(root / "cabinet" / "secrets" / "vault")
                issue_staff(conn, Vault(key), confirm, login, out, None)
        elif action == "retire":
            if (
                account.state != "suspended"
                or not casebook
                or casebook.resolve().is_relative_to(root.resolve())
            ):
                raise SetupError(
                    "Приостановите организацию и укажите финальную выгрузку вне комплекта"
                )
            current = totals(conn, account)
            if current["pending_delivery"]:
                raise SetupError("Сначала завершите сверку очереди заявок")
            result["totals"] = current
            result["counts"] = verify_export(conn, account, casebook)
            if apply:
                retire(conn, confirm, confirm)
        elif action in ("fence", "suspend", "resume"):
            if action != "fence" and (action == "resume") != (account.state == "suspended"):
                raise SetupError("Операция не соответствует текущему состоянию организации")
            if apply:
                result["revoked"] = access(conn, confirm, action)
        else:
            raise SetupError("Неполные параметры операции")
        result["mode"] = "applied" if apply else "preview"
        if apply:
            result["after"] = identify(conn, root, plan, action).header()
        return result
