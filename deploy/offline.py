from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
from pathlib import Path
from typing import Any

TARGETS = ("application", "point", "operator", "edge")
FILES = ("manage.py", "images.tar.gz", "README.md")
PLANNER_FILES = (*FILES, "plan.html")
ARCHES = ("amd64", "arm64")
DIGEST = re.compile("[0-9a-f]{64}")
NAMES = re.compile(
    "netdoctor-enterprise:(amd64|arm64)-(application|point|operator|edge)-([0-9a-f]{64})"
)
LOCAL = ("wizard", "check-plan", "prepare", "check")
REMOTE = (
    "database",
    "test-db",
    "upgrade",
    "reissue",
    "online",
    "verify-site",
    "overview",
    "fence",
    "suspend",
    "resume",
    "export",
    "export-privacy",
    "restore-privacy",
    "renew-staff",
    "retire",
)
PATHS = {
    "--out",
    "--certificates",
    "--catalog",
    "--setup",
    "--ca-file",
    "--casebook",
    "--privacy-file",
    "--trust",
    "--partner-file",
    "--previous",
    "--plan",
    "--root",
    "--owner-password-file",
}


class Invalid(ValueError):
    pass


def checksum(file: Path) -> str:
    if file.is_symlink() or not file.is_file():
        raise Invalid("В комплекте должны быть обычные файлы.")
    value = hashlib.sha256()
    with file.open("rb") as source:
        for chunk in iter(lambda: source.read(1_048_576), b""):
            value.update(chunk)
    return value.hexdigest()


def manifest(source: Path) -> dict[str, Any]:
    error = Invalid("Некорректная опись серверного комплекта.")
    if source.is_symlink() or not source.is_file() or source.stat().st_size > 8192:
        raise error
    data = json.loads(source.read_text(encoding="utf-8"))
    if (
        not isinstance(data, dict)
        or set(data) != {"format", "architecture", "images", "files"}
        or data["format"] not in ("servers.v1", "servers.v2")
        or data["architecture"] not in ARCHES
    ):
        raise error
    expected = PLANNER_FILES if data["format"] == "servers.v2" else FILES
    for group, names in (("images", TARGETS), ("files", expected)):
        entries = data[group]
        if (
            not isinstance(entries, dict)
            or set(entries) != set(names)
            or not all(isinstance(v, str) and DIGEST.fullmatch(v) for v in entries.values())
            or len(set(entries.values())) != len(entries)
        ):
            raise error
    return data


def tag(arch: str, target: str, digest: str) -> str:
    name = f"netdoctor-enterprise:{arch}-{target}-{digest}"
    if not NAMES.fullmatch(name):
        raise Invalid("Недопустимый идентификатор сборки.")
    return name


def references(data: dict[str, Any]) -> dict[str, str]:
    return {name: tag(data["architecture"], name, value) for name, value in data["images"].items()}


def verified(folder: Path, *, include_images: bool) -> dict[str, Any]:
    data = manifest(folder / "servers.json")
    for name in data["files"] if include_images else ("manage.py",):
        if checksum(folder / name) != data["files"][name]:
            raise Invalid(f"Контрольная сумма не совпала ({name}). Получите исходную поставку.")
    return data


def inspect_image(ref: str, arch: str) -> str | None:
    result = subprocess.run(
        ["docker", "image", "inspect", ref], capture_output=True, timeout=30, check=False
    )
    if result.returncode:
        if b"no such image" in result.stderr.lower() or b"no such object" in result.stderr.lower():
            return None
        raise Invalid("Docker не смог проверить локальный образ.")
    (image,) = json.loads(result.stdout)
    if image["Os"] != "linux" or image["Architecture"] != arch:
        raise Invalid("Платформа образа не совпала с платформой поставки.")
    config = image["Config"]
    content = [
        image["Os"],
        image["Architecture"],
        image["RootFS"]["Layers"],
        {
            name: config.get(name) or None
            for name in (
                "User",
                "Env",
                "Entrypoint",
                "Cmd",
                "WorkingDir",
                "Volumes",
                "OnBuild",
                "Labels",
                "ExposedPorts",
                "Healthcheck",
                "StopSignal",
                "Shell",
                "ArgsEscaped",
            )
        },
    ]
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def local_engine(arch: str) -> None:
    if os.name != "posix" or not os.getuid() or not os.getgid():
        raise Invalid("Запустите от непривилегированного пользователя Linux или macOS.")
    host = os.environ.get("DOCKER_HOST", "")
    if host and not host.startswith("unix://"):
        raise Invalid("Выберите локальный сокет Docker.")
    endpoint = subprocess.check_output(
        ["docker", "context", "inspect", "--format", '{{(index .Endpoints "docker").Host}}'],
        text=True,
        timeout=20,
    ).strip()
    if not endpoint.startswith("unix://"):
        raise Invalid("Выберите локальный контекст Docker.")
    system = subprocess.check_output(
        ["docker", "version", "--format", "{{.Server.Os}}/{{.Server.Arch}}"], text=True, timeout=20
    ).strip()
    if system != "linux/" + arch:
        raise Invalid(f"Для этой поставки нужен Docker linux/{arch}.")
    subprocess.run(
        ["docker", "compose", "version"], check=True, timeout=20, stdout=subprocess.DEVNULL
    )


def ready(data: dict[str, Any]) -> bool:
    complete = True
    for name, ref in references(data).items():
        digest = inspect_image(ref, data["architecture"])
        if digest is None:
            complete = False
        elif digest != data["images"][name]:
            raise Invalid(f"Метка {name} занята другой сборкой. Загрузка отменена.")
    return complete


def install(folder: Path, data: dict[str, Any]) -> None:
    if not ready(data):
        subprocess.run(
            ["docker", "image", "load", "--quiet", "--input", folder / "images.tar.gz"],
            check=True,
            timeout=600,
            stdout=subprocess.DEVNULL,
        )
        if not ready(data):
            raise Invalid("После импорта доступны не все образы.")
    print("Сверены 4 образа. Службы не запущены.")


def parameters(args: list[str]) -> list[str]:
    if not args or args[0] not in (*LOCAL, *REMOTE):
        raise Invalid("Укажите действие мастера установки.")
    params = [args[0]]
    i = 1
    while i < len(args):
        option = args[i]
        i += 1
        if option in {"--apply", "--help", "--services-only"}:
            params.append(option)
            continue
        if option not in PATHS | {
            "--confirm-org",
            "--confirm-installation",
            "--login",
            "--sha256",
        } or i >= len(args):
            raise Invalid(
                "Проверьте параметры мастера. Для путей нужны значения относительно рабочего каталога."
            )
        value = args[i]
        i += 1
        if option == "--sha256":
            if not DIGEST.fullmatch(value):
                raise Invalid("Проверьте контрольную сумму из доверенного журнала снимков.")
        elif option == "--confirm-installation":
            if not re.fullmatch("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", value):
                raise Invalid("Сверьте идентификатор установки.")
        elif option in {"--confirm-org", "--login"}:
            if not re.fullmatch("[a-z0-9_-]{2,40}", value):
                raise Invalid("Проверьте код организации или логин.")
        else:
            local = Path(value)
            if local.is_absolute() or ".." in local.parts or not local.parts:
                raise Invalid("Укажите относительный путь внутри рабочей папки.")
            value = str(Path("/workspace") / local)
        params.extend((option, value))
    if args[0] in {"wizard", "prepare", "check-plan", "verify-site"}:
        params.extend(("--bundle", "/servers.json"))
    return params


def admin(folder: Path, data: dict[str, Any], work: Path, args: list[str]) -> None:
    params = parameters(args)
    if work.is_symlink() or not work.is_dir():
        raise Invalid("Создайте отдельный рабочий каталог владельца с режимом 700.")
    path = work.resolve()
    here = folder.resolve()
    info = path.stat()
    if (
        path.is_relative_to(here)
        or here.is_relative_to(path)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o700
        or any(c in str(path) + str(here) for c in (",", '"', "\n", "\r"))
    ):
        raise Invalid("Выберите отдельный каталог владельца с режимом 700 вне папки поставки.")
    ref = references(data)["operator"]
    if inspect_image(ref, data["architecture"]) != data["images"]["operator"]:
        raise Invalid("Сначала выполните load для этой версии комплекта.")
    command = [
        "docker",
        "run",
        "--rm",
        "--pull=never",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=64",
        "--network",
        "none" if params[0] in LOCAL else "bridge",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--mount",
        f"type=bind,source={path},target=/workspace",
        "--mount",
        f"type=bind,source={here / 'servers.json'},target=/servers.json,readonly",
    ]
    if params[0] == "wizard":
        command.append("--interactive")
    result = subprocess.run([*command, ref, *params], check=False)
    if result.returncode:
        raise SystemExit(result.returncode)


def main() -> None:
    parser = argparse.ArgumentParser(description="Серверная поставка NetDoctor без реестра образов")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("verify", help="Сверить состав комплекта без Docker")
    commands.add_parser("load", help="Загрузить и проверить образы в локальном Docker")
    commands.add_parser("status", help="Проверить установленные образы")
    control = commands.add_parser("admin", help="Запустить мастер в изолированном контейнере")
    control.add_argument("work", type=Path)
    control.add_argument("parameters", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    folder = Path(__file__).resolve().parent
    try:
        data = verified(folder, include_images=args.action in ("verify", "load"))
        if args.action != "admin":
            print("NetDoctor · linux/" + data["architecture"], flush=True)
        if args.action == "verify":
            print("Состав и контрольные суммы совпадают с servers.json.")
            return
        local_engine(data["architecture"])
        if args.action == "load":
            install(folder, data)
        elif args.action == "status":
            if not ready(data):
                raise Invalid("Не все образы доступны. Выполните load.")
            print("Все 4 образа соответствуют комплекту.")
        else:
            admin(folder, data, args.work, args.parameters)
    except Invalid as error:
        raise SystemExit(str(error)) from None
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        raise SystemExit(
            "Проверьте целостность поставки, доступ к Docker и свободное место."
        ) from None


if __name__ == "__main__":
    main()
