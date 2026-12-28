import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, NamedTuple
from uuid import UUID, uuid4

import psycopg
from cryptography.fernet import InvalidToken
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, ValidationError

from common.files import restricted_file
from server.adapters import Vault
from server.repository import Queries

from . import SetupError

BATCH = 512
PAGE_LIMIT = 524288
Connection = psycopg.Connection[tuple[Any, ...]]


class Permission(NamedTuple):
    receipt: UUID
    received: AwareDatetime
    expires: AwareDatetime
    revoked: AwareDatetime | None
    erased: AwareDatetime | None
    training: StrictBool


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["privacy.v1"]
    installation: UUID
    organization: str
    environment: str
    capture: UUID
    captured_at: AwareDatetime
    total: int = Field(strict=True, ge=0)


class Page(BaseModel):
    model_config = ConfigDict(extra="forbid")
    manifest: Manifest
    position: int = Field(strict=True, ge=0)
    rows: list[Permission] = Field(max_length=BATCH)


@dataclass(frozen=True)
class Scope:
    installation: UUID
    organization: str
    environment: str
    vault: Vault

    def accepts(self, doc: Manifest) -> bool:
        return (
            doc.installation == self.installation
            and doc.organization == self.organization
            and doc.environment == self.environment
        )


def summary(meta: Manifest, digest: str) -> dict[str, Any]:
    return {
        "format": meta.format,
        "captured_at": meta.captured_at.isoformat(),
        "receipts": meta.total,
        "sha256": digest,
    }


def snapshot(conn: Connection, scope: Scope, destination: Path) -> dict[str, Any]:
    if conn.execute("SHOW transaction_isolation").fetchone() not in (
        ("repeatable read",),
        ("serializable",),
    ):
        raise SetupError("Для сверки прав нужен единый снимок базы")
    org = scope.installation
    info = conn.execute("SELECT now(),count(*) FROM receipts WHERE org=%s", (org,)).fetchone()
    if not info:
        raise SetupError("Не удалось проверить число квитанций")
    meta = Manifest(
        format="privacy.v1",
        installation=org,
        organization=scope.organization,
        environment=scope.environment,
        capture=uuid4(),
        captured_at=info[0],
        total=info[1],
    )
    destination.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
    digest = hashlib.sha256()
    with (
        tempfile.NamedTemporaryFile(dir=destination.parent) as output,
        conn.cursor(name="privacy_export") as rows,
    ):
        rows.execute(
            "SELECT r.id,r.received_at,r.expires_at,r.revoked_at,r.erased_at,"
            "coalesce(b.training,false) FROM receipts r LEFT JOIN report_bodies b "
            "ON (b.org,b.receipt_id)=(r.org,r.id) WHERE r.org=%s ORDER BY r.id",
            (org,),
        )
        offset = 0
        while True:
            batch = [Permission(*row) for row in rows.fetchmany(BATCH)]
            if len(batch) != min(BATCH, meta.total - offset):
                raise SetupError("Изменился состав квитанций")
            page = Page(manifest=meta, position=offset, rows=batch)
            line = scope.vault.seal(page.model_dump(mode="json")) + b"\n"
            if len(line) > PAGE_LIMIT:
                raise SetupError("Не удалось упаковать права отчётов")
            digest.update(line)
            output.write(line)
            offset += len(batch)
            if offset == meta.total:
                break
        output.flush()
        os.fsync(output.fileno())
        Queries(conn).audit(org, None, "privacy.exported", meta.capture)
        os.link(output.name, destination)
    return summary(meta, digest.hexdigest())


def unpack(scope: Scope, line: bytes) -> Page:
    if not line.endswith(b"\n") or len(line) > PAGE_LIMIT:
        raise SetupError("Файл прав неполный или повреждён")
    try:
        page = Page.model_validate(scope.vault.open(line[:-1]))
    except (InvalidToken, ValidationError, ValueError, TypeError) as error:
        raise SetupError("Проверьте ключ и целостность файла прав") from error
    if not scope.accepts(page.manifest):
        raise SetupError("Файл прав относится к другой установке или среде")
    return page


def stage(conn: Connection, scope: Scope, source: Path, expected: str) -> Manifest:
    conn.execute(
        "CREATE TEMPORARY TABLE receipt_rights("
        "receipt uuid PRIMARY KEY, received timestamptz NOT NULL, expires timestamptz NOT NULL,"
        "revoked timestamptz, erased timestamptz, training boolean NOT NULL,"
        "CHECK(expires>received),CHECK(erased IS NULL OR revoked IS NOT NULL)) ON COMMIT DROP"
    )
    digest = hashlib.sha256()
    position = 0
    meta = None
    with (
        restricted_file(source) as stream,
        conn.cursor() as cursor,
        cursor.copy("COPY pg_temp.receipt_rights FROM STDIN") as target,
    ):
        while True:
            line = stream.readline(PAGE_LIMIT + 1)
            page = unpack(scope, line)
            if not meta:
                meta = page.manifest
            if (
                page.manifest != meta
                or page.position != position
                or len(page.rows) != min(BATCH, meta.total - position)
            ):
                raise SetupError("Нарушена последовательность страниц файла прав")
            digest.update(line)
            for record in page.rows:
                target.write_row(record)
            position += len(page.rows)
            if position == meta.total:
                break
        if stream.read(1) or digest.hexdigest() != expected:
            raise SetupError("Файл прав не совпадает с контрольной суммой")
    return meta


def compare(conn: Connection, scope: Scope, meta: Manifest) -> dict[str, int]:
    conn.execute(
        """
        CREATE TEMPORARY TABLE privacy_changes ON COMMIT DROP AS
        SELECT r.id,
            s.receipt IS NULL AND r.expires_at>now() AND r.erased_at IS NULL AS missing,
            s.receipt IS NOT NULL AS matched,
            s.expires<r.expires_at AS shorten,
            r.revoked_at IS NULL AND s.revoked IS NOT NULL AS revoke,
            r.erased_at IS NULL AND s.erased IS NOT NULL AS erase,
            b.training AND (NOT s.training OR s.revoked IS NOT NULL OR r.revoked_at IS NOT NULL
                OR least(r.expires_at,s.expires)<=now()) AS stop_training,
            (r.revoked_at IS NOT NULL OR s.revoked IS NOT NULL
                OR least(r.expires_at,s.expires)<=now()) AS remove_signals
        FROM receipts r
        LEFT JOIN report_bodies b ON (b.org,b.receipt_id)=(r.org,r.id)
        LEFT JOIN pg_temp.receipt_rights s ON (s.receipt,s.received)=(r.id,r.received_at)
        WHERE r.org=%s
        """,
        (scope.installation,),
    )
    row = conn.execute(
        """
        SELECT count(*) FILTER(WHERE missing), count(*) FILTER(WHERE matched),
            count(*) FILTER(WHERE shorten), count(*) FILTER(WHERE revoke),
            count(*) FILTER(WHERE erase), count(*) FILTER(WHERE matched AND stop_training)
        FROM pg_temp.privacy_changes
        """
    ).fetchone()
    if not row:
        raise SetupError("Не удалось сопоставить квитанции")
    return {
        "unresolved": row[0],
        "matched": row[1],
        "not_in_backup": meta.total - row[1],
        "shorten": row[2],
        "revoke": row[3],
        "erase": row[4],
        "stop_training": row[5],
    }


def restrict(conn: Connection, org: UUID, capture: UUID) -> None:
    conn.execute(
        """
        UPDATE receipts r SET expires_at=least(r.expires_at,s.expires),
            revoked_at=coalesce(r.revoked_at,s.revoked),erased_at=coalesce(r.erased_at,s.erased)
        FROM pg_temp.receipt_rights s JOIN pg_temp.privacy_changes c ON c.id=s.receipt
        WHERE r.org=%s AND r.id=s.receipt AND c.matched AND (c.shorten OR c.revoke OR c.erase)
        """,
        (org,),
    )
    conn.execute(
        "DELETE FROM observations o USING pg_temp.privacy_changes c "
        "WHERE o.org=%s AND o.receipt_id=c.id AND c.matched AND c.remove_signals",
        (org,),
    )
    conn.execute(
        "UPDATE report_bodies b SET training=false FROM pg_temp.privacy_changes c "
        "WHERE b.org=%s AND b.receipt_id=c.id AND c.matched AND c.stop_training AND NOT c.erase",
        (org,),
    )
    conn.execute(
        "DELETE FROM report_bodies b USING pg_temp.privacy_changes c "
        "WHERE b.org=%s AND b.receipt_id=c.id AND c.matched AND c.erase",
        (org,),
    )
    Queries(conn).audit(org, None, "privacy.reconciled", capture)


def reconcile(
    conn: Connection, scope: Scope, source: Path, expected: str, *, apply: bool
) -> dict[str, Any]:
    if not re.fullmatch("[0-9a-f]{64}", expected):
        raise SetupError("Проверьте контрольную сумму из доверенного журнала снимков")
    org = scope.installation
    state = conn.execute(
        "SELECT enabled,retired_at FROM organizations WHERE id=%s AND slug=%s FOR UPDATE",
        (org, scope.organization),
    ).fetchone()
    if state != (False, None):
        raise SetupError("Для сверки приостановите организацию на изолированной копии")
    meta = stage(conn, scope, source, expected)
    if not conn.execute("SELECT 1 WHERE %s<=clock_timestamp()", (meta.captured_at,)).fetchone():
        raise SetupError("Сверьте часы сервера и время получения файла прав")
    if apply:
        conn.execute("LOCK TABLE receipts,report_bodies,observations IN SHARE ROW EXCLUSIVE MODE")
    plan = compare(conn, scope, meta)
    if apply:
        if plan["unresolved"]:
            raise SetupError("Есть квитанции без подтверждения. Оставьте установку отключённой")
        restrict(conn, org, meta.capture)
    return {**summary(meta, expected), "changes": plan}
