import argparse
import json
import ssl
import sys
from pathlib import Path
from uuid import UUID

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
from .operations import OPERATIONS, operate
from .plan import Deployment, wizard
from .verification import reference, verify_site


def inputs() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Подготовка выделенной установки NetDoctor")
    commands = parser.add_subparsers(dest="action", required=True)
    draft = commands.add_parser("wizard", help="Составить закрытый план без паролей")
    draft.add_argument("--out", type=Path, required=True)
    validate = commands.add_parser(
        "check-plan", help="Проверить поля и соответствие плана поставке без сети"
    )
    validate.add_argument("--plan", type=Path, required=True)
    build = commands.add_parser(
        "prepare", help="Создать отдельные каталоги пяти серверов без сетевых обращений"
    )
    build.add_argument("--plan", type=Path, required=True)
    build.add_argument("--certificates", type=Path, required=True)
    build.add_argument("--out", type=Path, required=True)
    for subcommand in (draft, build, validate):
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
    for name, title in OPERATIONS.items():
        cmd = commands.add_parser(name, help=title)
        cmd.add_argument("--root", type=Path, required=True)
        cmd.add_argument("--owner-password-file", type=Path, required=True)
        cmd.add_argument("--confirm-org", required=True)
        if name != "overview":
            cmd.add_argument("--confirm-installation", type=UUID, required=True)
        if name in {"export", "export-privacy", "renew-staff"}:
            cmd.add_argument("--out", type=Path, required=True)
        if name == "renew-staff":
            cmd.add_argument("--login", required=True)
        if name == "restore-privacy":
            cmd.add_argument("--privacy-file", type=Path, required=True)
            cmd.add_argument("--sha256", required=True, help="Сумма из доверенного журнала снимков")
        if name == "retire":
            cmd.add_argument("--casebook", type=Path, required=True)
        if name not in ("overview", "export", "export-privacy"):
            cmd.add_argument(
                "--apply", action="store_true", help="Выполнить операцию после проверки"
            )
    online = commands.add_parser(
        "online", help="Проверить публикацию сайта и кворум точек на указанных в плане адресах"
    )
    online.add_argument("--plan", type=Path, required=True)
    verify = commands.add_parser(
        "verify-site", help="Сверить установку и публичные файлы с утверждёнными образцами"
    )
    verify.add_argument("--plan", type=Path, required=True)
    verify.add_argument("--bundle", type=Path)
    verify.add_argument("--setup", type=Path, required=True)
    verify.add_argument(
        "--ca-file", type=Path, help="Корневые сертификаты HTTPS для внутренней площадки"
    )
    verify.add_argument("--confirm-installation", type=UUID, required=True)
    scope = verify.add_mutually_exclusive_group(required=True)
    scope.add_argument(
        "--services-only", action="store_true", help="Проверить службы без подтверждения поставки"
    )
    scope.add_argument("--catalog", type=Path)
    verify.add_argument("--trust", type=Path)
    return parser.parse_args()


def run() -> None:
    args = inputs()
    if args.action in OPERATIONS:
        result = operate(
            args.action,
            args.root,
            args.owner_password_file,
            args.confirm_org,
            installation=getattr(args, "confirm_installation", None),
            login=getattr(args, "login", None),
            out=getattr(args, "out", None),
            casebook=getattr(args, "casebook", None),
            privacy_file=getattr(args, "privacy_file", None),
            sha256=getattr(args, "sha256", None),
            apply=getattr(args, "apply", False),
        )
        print(json.dumps(result, ensure_ascii=False))
        return
    if args.action == "wizard":
        private(args.out, wizard(args.bundle).model_dump_json(indent=2, exclude_none=True).encode())
        print("План записан. Проверьте адреса и идентификаторы образов, затем запустите prepare.")
        return
    if args.action in {"check-plan", "verify-site"}:
        specification = Deployment.load(args.plan)
        if args.bundle:
            specification.verify_bundle(args.bundle)
        elif specification.format == "deployment.offline.v1":
            raise SetupError("Для автономного плана нужна опись поставки --bundle.")
        if args.action == "verify-site":
            expected = reference(
                specification,
                args.confirm_installation,
                args.setup,
                services_only=args.services_only,
                catalog=args.catalog,
                trust=args.trust,
            )
            tls = ssl.create_default_context(cafile=args.ca_file) if args.ca_file else True
            with httpx.Client(
                timeout=5, verify=tls, trust_env=False, follow_redirects=False
            ) as client:
                verified = verify_site(expected, client)
            print(json.dumps(verified))
            if verified["status"] != "matched":
                raise SystemExit(2)
            return
        print(
            json.dumps(
                {
                    "plan": "valid",
                    "environment": specification.environment,
                    "format": specification.format,
                    "matched_bundle": args.bundle is not None,
                }
            )
        )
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
            print(
                "Срок действия одного из сертификатов меньше двух недель. Запланируйте замену.",
                file=sys.stderr,
            )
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
            "Схема установлена. Проверьте роли через test-db и передайте приглашение администратору закрытым способом.",
            file=sys.stderr,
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
