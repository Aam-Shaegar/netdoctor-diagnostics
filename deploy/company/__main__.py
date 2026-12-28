import argparse
import json
from pathlib import Path

import httpx
import psycopg
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from pydantic import ValidationError

from common.files import private

from . import SetupError
from .database import install, ready
from .health import inspect
from .layout import check, create
from .maintenance import reissue, upgrade
from .plan import Deployment, wizard


def inputs() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Подготовка выделенной установки NetDoctor")
    commands = parser.add_subparsers(dest="action", required=True)
    draft = commands.add_parser("wizard", help="Составить закрытый план без паролей")
    draft.add_argument("--out", type=Path, required=True)
    build = commands.add_parser(
        "prepare", help="Создать отдельные каталоги пяти серверов без сетевых обращений"
    )
    build.add_argument("--plan", type=Path, required=True)
    build.add_argument("--certificates", type=Path, required=True)
    build.add_argument("--out", type=Path, required=True)
    for subcommand in (draft, build):
        subcommand.add_argument("--bundle", type=Path, help="Опись автономной серверной поставки")
    build.add_argument(
        "--previous",
        type=Path,
        help="Сохранить действующие ключи этой компании при обновлении и замене сертификатов",
    )
    build.add_argument(
        "--partner-file", type=Path, help="Закрытый файл адреса и ключа собственной системы заявок"
    )
    build.add_argument("--catalog", type=Path, help="Каталог установщиков канала stable")
    build.add_argument("--trust", type=Path, help="Открытый ключ каталога из доверенного источника")
    for name, title in (
        ("check", "Проверить файлы без сети"),
        ("database", "Установить схему и роли в пустом выделенном кластере"),
        ("test-db", "Проверить доступ двух ролей и версию БД"),
        ("reissue", "Заменить первое приглашение до активации сотрудника"),
        ("upgrade", "Проверить план обновления существующей установки и применить по запросу"),
    ):
        command = commands.add_parser(name, help=title)
        command.add_argument("--root", type=Path, required=True)
        if name == "upgrade":
            command.add_argument(
                "--apply",
                action="store_true",
                help="Применить миграции и обновить права в одной транзакции",
            )
        if name == "reissue":
            command.add_argument("--out", type=Path, required=True)
        if name in {"database", "upgrade", "reissue"}:
            command.add_argument("--owner-password-file", type=Path, required=True)
            command.add_argument("--confirm-org", required=True)
    online = commands.add_parser(
        "online", help="Проверить публикацию сайта и кворум точек на указанных в плане адресах"
    )
    online.add_argument("--plan", type=Path, required=True)
    return parser.parse_args()


def run() -> None:
    args = inputs()
    if args.action == "wizard":
        private(args.out, wizard(args.bundle).model_dump_json(indent=2, exclude_none=True).encode())
        print("План записан. Проверьте адреса и идентификаторы образов, затем запустите prepare.")
        return
    if args.action in {"prepare", "check"}:
        if args.action == "prepare" and args.bundle:
            Deployment.load(args.plan).verify_bundle(args.bundle)
        days = (
            create(
                args.plan,
                args.certificates,
                args.out,
                previous=args.previous,
                catalog=args.catalog,
                trust=args.trust,
                partner_file=args.partner_file,
            )
            if args.action == "prepare"
            else check(args.root)
        )
        print(json.dumps({"layout": "valid", "remaining_tls_days": days}))
        if min(days.values()) < 14:
            print("Срок действия одного из сертификатов меньше двух недель. Запланируйте замену.")
        return
    if args.action == "reissue":
        reissue(args.root, args.owner_password_file, args.confirm_org, args.out)
        print("Новое приглашение сохранено. Предыдущий код отозван.")
        return
    if args.action == "upgrade":
        print(
            json.dumps(
                upgrade(args.root, args.owner_password_file, args.confirm_org, apply=args.apply)
            )
        )
        return
    if args.action == "database":
        steps = install(args.root, args.owner_password_file, args.confirm_org)
        print(json.dumps({"applied": steps, "invitation": "first-entry.json"}))
        print(
            "Схема установлена. Проверьте роли через test-db и передайте приглашение администратору закрытым способом."
        )
        return
    if args.action == "test-db":
        print(json.dumps(ready(args.root)))
        return
    plan = Deployment.load(args.plan)
    with httpx.Client(timeout=5, trust_env=False, follow_redirects=False) as client:
        status = inspect(plan, client)
    print(json.dumps(status))
    if not all(status.values()):
        raise SystemExit(2)


def main() -> None:
    try:
        run()
    except FileExistsError:
        raise SystemExit("Этот путь уже занят. Существующие файлы сохранены.") from None
    except ValidationError as error:
        bad = {
            str(item["loc"][0])
            if item["loc"] and item["loc"][0] in Deployment.model_fields
            else "план"
            for item in error.errors(include_input=False)
        }
        raise SystemExit(
            "Проверьте параметры площадок и сборок (" + ", ".join(sorted(bad)) + ")"
        ) from None
    except psycopg.Error as error:
        raise SystemExit(
            f"Операция БД не подтверждена ({error.sqlstate or 'соединение'}). Проверьте TLS, подключение, состояние схемы и роли."
        ) from None
    except (OSError, EOFError):
        raise SystemExit("Проверьте состав каталогов, доступ к файлам и свободное место.") from None
    except (
        InvalidSignature,
        UnsupportedAlgorithm,
        TypeError,
        KeyError,
        UnicodeError,
        json.JSONDecodeError,
    ):
        raise SystemExit("Некорректный сертификат, формат ключа или структура набора.") from None
    except SetupError as error:
        raise SystemExit(str(error)) from None
    except (ValueError, RuntimeError):
        raise SystemExit(
            "Проверьте параметры, формат сертификатов, подпись каталога и права доступа к ключам."
        ) from None


if __name__ == "__main__":
    main()
