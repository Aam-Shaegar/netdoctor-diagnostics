import hashlib
import hmac
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg_pool import ConnectionPool

from common.environment import managed
from common.files import secret

from .repository import Queries


def configured_dsn() -> str:
    location = os.environ.get("ND_DATABASE_URL_FILE")
    direct = os.environ.get("ND_DATABASE_URL")
    if location and direct:
        raise ValueError("Укажите один источник параметров подключения")
    value = secret(Path(location)).decode() if location else direct
    if not value:
        raise ValueError("Для подключения требуется ND_DATABASE_URL_FILE или ND_DATABASE_URL")
    if managed():
        options = conninfo_to_dict(value)
        host = options.get("host")
        if (
            not location
            or not isinstance(host, str)
            or not host
            or any(not name or name.startswith("/") for name in host.split(","))
            or options.get("sslmode") != "verify-full"
            or not options.get("sslrootcert")
        ):
            raise ValueError(
                "Стенду и рабочей БД нужен файл подключения с проверкой сертификата и имени сервера"
            )
    return value


def migrate(dsn: str, through: str | None = None) -> list[str]:
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        return apply_schema(conn, through)


def apply_schema(conn: psycopg.Connection, through: str | None = None) -> list[str]:
    applied = []
    root = Path(__file__).with_name("migrations")
    conn.execute("SELECT pg_advisory_xact_lock(820714)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_versions (name text PRIMARY KEY, digest text NOT NULL,"
        " applied_at timestamptz NOT NULL DEFAULT now())"
    )
    known: dict[str, str] = dict(conn.execute("SELECT name,digest FROM schema_versions"))
    files = sorted(root.glob("*.sql"))
    if through is not None:
        names = [path.name for path in files]
        files = files[: names.index(through) + 1]
    if set(known) - {file.name for file in files}:
        raise RuntimeError("В базе более новая версия схемы")
    for file in files:
        content = file.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if file.name in known:
            if known[file.name] != digest:
                raise RuntimeError(f"Изменилась применённая миграция {file.name}")
            continue
        conn.execute(content.decode())
        conn.execute("INSERT INTO schema_versions(name,digest) VALUES(%s,%s)", (file.name, digest))
        applied.append(file.name)
    return applied


class Database:
    def __init__(
        self,
        dsn: str,
        capacity: int = 8,
        *,
        organization: str | None = None,
        proof: Callable[[UUID], bytes] | None = None,
        require_binding: bool = False,
    ):
        if require_binding and (not organization or not proof):
            raise ValueError("Для проверки ключа нужны сайт и хранилище компании")
        self.proof = proof
        self.require_binding = require_binding
        self.binding: bytes | None = None
        self.organization = organization
        self.bound: UUID | None = None
        self.pool = ConnectionPool(
            dsn,
            min_size=1,
            max_size=capacity,
            max_waiting=32,
            timeout=3,
            open=False,
            kwargs={"connect_timeout": 4, "autocommit": True},
        )

    def start(self) -> None:
        self.pool.open(wait=True, timeout=8)
        if self.organization:
            with self.pool.connection() as conn:
                row = conn.execute(
                    "SELECT id,key_binding FROM organizations WHERE slug=%s AND retired_at IS NULL",
                    (self.organization,),
                ).fetchone()
                if not row:
                    raise RuntimeError("Организация сайта не подключена")
                bound, binding = row
                if binding is not None:
                    if not self.proof or not hmac.compare_digest(self.proof(bound), binding):
                        raise RuntimeError("Ключ хранилища или среда не соответствуют установке")
                elif self.require_binding:
                    raise RuntimeError("Сначала свяжите ключ с установкой при обновлении базы")
                self.bound = bound
                self.binding = binding
        elif self.proof is not None:
            with self.pool.connection() as conn:
                if conn.execute(
                    "SELECT 1 FROM organizations WHERE key_binding IS NOT NULL LIMIT 1"
                ).fetchone():
                    raise RuntimeError("Для выделенной установки требуется профиль сайта")

    def close(self) -> None:
        self.pool.close()

    @contextmanager
    def transaction(self) -> Iterator[Queries]:
        with self.pool.connection() as conn, conn.transaction():
            conn.execute("SET LOCAL statement_timeout = '4s'")
            conn.execute("SET LOCAL lock_timeout = '2s'")
            conn.execute("SET LOCAL TIME ZONE 'UTC'")
            yield Queries(conn, self.bound)

    def delivery_health(self) -> dict[str, float]:
        with self.transaction() as tx:
            return tx.delivery_health()

    def ready(self) -> bool:
        with self.pool.connection() as conn:
            writable = conn.execute(
                "SELECT NOT pg_is_in_recovery() AND current_setting('transaction_read_only') = 'off'"
            ).fetchone()
            if not writable or not writable[0]:
                return False
            if (
                self.organization
                and not conn.execute(
                    "SELECT 1 FROM organizations WHERE id=%s AND slug=%s AND enabled AND key_binding IS NOT DISTINCT FROM %s::bytea",
                    (self.bound, self.organization, self.binding),
                ).fetchone()
            ):
                return False
            known: dict[str, str] = dict(conn.execute("SELECT name,digest FROM schema_versions"))
            root = Path(__file__).with_name("migrations")
            return bool(known) and known == {
                f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in root.glob("*.sql")
            }
