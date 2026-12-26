import argparse
import json
import os
import re
from pathlib import Path
from uuid import uuid4

import psycopg
from cryptography.fernet import Fernet

from .adapters import Vault, secret
from .database import Database, migrate
from .domain import Role
from .repository import Queries
from .service import Service


def private(path: Path, value: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "wb") as target:
        target.write(value)
        target.flush()
        os.fsync(target.fileno())


def onboard(
    dsn: str, vault: Vault, organization: str, users: dict[str, Role], destination: Path
) -> None:
    if not re.fullmatch(r"[a-z0-9_-]{2,40}", organization) or not users:
        raise ValueError("Нужны код организации и роли сотрудников")
    org = uuid4()
    credentials = {}
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        conn.execute("INSERT INTO organizations(id,slug) VALUES(%s,%s)", (org, organization))
        data = Queries(conn)
        data.audit(org, None, "organization.created", org)
        for login, role in users.items():
            user = uuid4()
            raw, digest, factor = vault.create_staff(login)
            conn.execute(
                "INSERT INTO staff(org,id,role,login,credential,factor) VALUES(%s,%s,%s,%s,%s,%s)",
                (org, user, role.value, login, digest, factor),
            )
            data.audit(org, None, "staff.created", user)
            credentials[login] = {**raw, "organization": organization, "role": role.value}
        private(destination, json.dumps(credentials, indent=2).encode())


def main() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("init-key", "migrate", "purge"):
        commands.add_parser(name)
    create = commands.add_parser("onboard")
    create.add_argument("--org", required=True)
    create.add_argument("--out", type=Path, required=True)
    create.add_argument("--user", action="append", metavar="LOGIN=ROLE", required=True)
    args = parser.parse_args()
    if args.action == "init-key":
        private(Path(os.environ["ND_VAULT_FILE"]), Fernet.generate_key())
        print("Создан ключ с правами владельца")
        return
    dsn = os.environ["ND_DATABASE_URL"]
    if args.action == "migrate":
        print(migrate(dsn))
        return
    vault = Vault(secret(Path(os.environ["ND_VAULT_FILE"])))
    if args.action == "onboard":
        accounts = {
            login: Role(value) for login, value in (pair.split("=", 1) for pair in args.user)
        }
        if len(accounts) != len(args.user):
            parser.error("Повтор логина")
        onboard(dsn, vault, args.org, accounts, args.out)
        print("Создана организация. Данные первого входа записаны в закрытый файл")
        return
    database = Database(dsn)
    database.start()
    try:
        print("Удалено истёкших квитанций", Service(database, vault).purge())
    finally:
        database.close()


if __name__ == "__main__":
    main()
