import argparse
import os
from pathlib import Path

import psycopg
from cryptography.fernet import Fernet

from common.files import private, secret

from .adapters import Vault
from .database import Database, configured_dsn, migrate
from .domain import Role
from .lifecycle import access, bootstrap, export_cases, issue_staff, onboard, retire
from .service import utc


def run() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("init-key", "migrate", "purge"):
        commands.add_parser(name)
    for name in (
        "onboard",
        "bootstrap",
        "add-staff",
        "renew-staff",
        "fence",
        "suspend",
        "resume",
        "export",
        "retire",
    ):
        command = commands.add_parser(name)
        command.add_argument("--org", required=True)
        if name in {"bootstrap", "onboard", "add-staff", "renew-staff", "export"}:
            command.add_argument("--out", type=Path, required=True)
        if name == "onboard":
            command.add_argument("--user", action="append", metavar="LOGIN=ROLE", required=True)
        if name in {"bootstrap", "add-staff", "renew-staff"}:
            command.add_argument("--login", required=True)
        if name == "add-staff":
            command.add_argument("--role", choices=list(Role), required=True)
        if name == "retire":
            command.add_argument("--confirm-org", required=True)
    args = parser.parse_args()
    if args.action == "init-key":
        private(Path(os.environ["ND_VAULT_FILE"]), Fernet.generate_key())
        print("Создан ключ с правами владельца")
        return
    dsn = configured_dsn()
    if args.action == "migrate":
        print(migrate(dsn))
    elif args.action in {"fence", "suspend", "resume"}:
        print("Отозваны доступы", access(dsn, args.org, args.action))
    elif args.action == "export":
        print("Выгружены записи", export_cases(dsn, args.org, args.out))
    elif args.action == "retire":
        retire(dsn, args.org, args.confirm_org)
        print("Обслуживание прекращено. Сохранены агрегаты расчётов и аудит")
    elif args.action == "purge":
        database = Database(dsn)
        database.start()
        try:
            with database.transaction() as tx:
                removed = tx.purge(utc())
            print("Удалено истёкших квитанций", removed)
        finally:
            database.close()
    else:
        vault = Vault(secret(Path(os.environ["ND_VAULT_FILE"])))
        if args.action == "bootstrap":
            bootstrap(dsn, vault, args.org, args.login, args.out)
            print("Одноразовое приглашение записано в закрытый файл")
            return
        if args.action == "onboard":
            accounts = {
                login: Role(value) for login, value in (pair.split("=", 1) for pair in args.user)
            }
            if len(accounts) != len(args.user):
                parser.error("Повтор логина")
            onboard(dsn, vault, args.org, accounts, args.out)
        else:
            issue_staff(
                dsn,
                vault,
                args.org,
                args.login,
                args.out,
                Role(args.role) if args.action == "add-staff" else None,
            )
        print("Данные входа записаны в закрытый файл")


def main() -> None:
    try:
        run()
    except FileExistsError:
        raise SystemExit("Укажите новый файл. Существующий не изменён") from None
    except (ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from None
    except (psycopg.Error, OSError, KeyError):
        raise SystemExit(
            "Операция не подтверждена. Проверьте конфигурацию, права и состояние базы"
        ) from None


if __name__ == "__main__":
    main()
