from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from common.files import secret
from server.adapters import Vault
from server.database import migrate
from server.domain import Role
from server.lifecycle import onboard

ROOT = Path("/run/secrets")


def setup() -> str:
    dsn = make_conninfo(
        host="postgres",
        dbname="netdoctor",
        user="nd_owner",
        password=secret(ROOT / "owner").decode(),
    )
    migrate(dsn)
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        conn.execute(Path(__file__).with_name("roles.sql").read_text())
        for group in ("nd_api", "nd_delivery"):
            user = "lab_" + group
            data = conninfo_to_dict(secret(ROOT / group).decode())
            if data["user"] != user or data["host"] != "postgres" or data["dbname"] != "netdoctor":
                raise ValueError("Нужны учётные записи отдельного стенда")
            exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (user,)).fetchone()
            if not exists:
                conn.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE {}").format(
                        sql.Identifier(user), sql.Literal(data["password"]), sql.Identifier(group)
                    )
                )
        known = conn.execute("SELECT 1 FROM organizations WHERE slug='lab'").fetchone()
    if not known:
        onboard(
            dsn,
            Vault(secret(ROOT / "vault")),
            "lab",
            {role.value: role for role in Role},
            Path("/private/staff.json"),
        )
    return dsn


if __name__ == "__main__":
    setup()
    print("Схема и четыре учётные записи стенда подготовлены")
