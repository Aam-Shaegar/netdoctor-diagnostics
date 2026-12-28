from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import json
import os
import re
import secrets
import socket
import stat
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any
from uuid import UUID

TARGETS = ("application", "point", "preview", "lab-observer", "postgres")
SERVICES = {
    "cabinet": "application",
    "delivery": "application",
    "postgres": "postgres",
    "provision": "preview",
    "alpha": "point",
    "beta": "point",
    "east": "lab-observer",
    "west": "lab-observer",
}
PORTS = (8710, 8711, 8712)
BASE = Path(__file__).resolve().parent
ROLES = ("admin", "agent", "engineer", "supervisor")


class Stop(RuntimeError):
    pass


def digest(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise Stop("Нужны все исходные файлы демонстрации без символических ссылок.")
    h = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1_048_576), b""):
            h.update(chunk)
    return h.hexdigest()


def docker(*args: str, timeout: int = 40, env: dict[str, str] | None = None) -> str:
    try:
        job = subprocess.run(
            ["docker", *args], capture_output=True, check=True, timeout=timeout, env=env
        )
        return job.stdout.decode("utf-8").strip()
    except FileNotFoundError:
        raise Stop("Установите и запустите Docker с поддержкой Compose.") from None
    except subprocess.CalledProcessError:
        raise Stop(
            "Команда Docker не выполнена. Проверьте запуск Docker, свободное место и доступ к локальным папкам."
        ) from None


def engine() -> None:
    if os.name != "posix" or not os.getuid():
        raise Stop("Запускайте стенд от своего пользователя на macOS или Linux.")
    host = os.environ.get("DOCKER_HOST", "")
    if host and not host.startswith("unix://"):
        raise Stop("Для показа используйте локальный Docker через сокет.")
    endpoint = docker("context", "inspect", "--format", '{{(index .Endpoints "docker").Host}}')
    if not endpoint.startswith("unix://"):
        raise Stop("Выберите локальный контекст Docker.")
    if docker("info", "--format", "{{.OSType}}") != "linux":
        raise Stop("Нужен Docker в режиме Linux.")
    docker("compose", "version")


def architecture() -> str:
    arch = docker("info", "--format", "{{.Architecture}}")
    if arch in ("arm64", "aarch64"):
        return "arm64"
    if arch in ("amd64", "x86_64"):
        return "amd64"
    raise Stop("Поддерживаются процессы Docker на arm64 и amd64.")


def identity(ref: str) -> str | None:
    job = subprocess.run(
        ["docker", "image", "inspect", ref], check=False, timeout=30, capture_output=True
    )
    if job.returncode:
        return None
    (obj,) = json.loads(job.stdout)
    config = obj["Config"]
    data = [
        obj["Os"],
        obj["Architecture"],
        obj["RootFS"]["Layers"],
        {
            key: config.get(key) or None
            for key in (
                "Cmd",
                "Entrypoint",
                "Env",
                "User",
                "WorkingDir",
                "Volumes",
                "Healthcheck",
                "ExposedPorts",
                "StopSignal",
            )
        },
    ]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def tag(machine: str, target: str, signature: str) -> str:
    if (
        machine not in ("arm64", "amd64")
        or target not in TARGETS
        or not re.fullmatch("[a-f0-9]{64}", signature)
    ):
        raise Stop("Некорректный образ демонстрации.")
    return "netdoctor-preview:" + machine + "-" + target + "-" + signature[:24]


def verify(pack: Path, *, stopping: bool = False) -> dict[str, Any]:
    path = pack / "preview.json"
    if path.is_symlink() or path.stat().st_size > 32768:
        raise Stop("Повреждено описание поставки.")
    doc = json.loads(path.read_bytes())
    expected = {
        "launch.py",
        "desk.html",
        "desk.css",
        "desk.js",
        "compose.lab.yaml",
        "images.tar.gz",
        "01 Запустить.command",
        "02 Остановить.command",
        "03 Проверить.command",
        "README.md",
    }
    if (
        doc.get("format") != "preview.v1"
        or set(doc["files"]) != expected
        or set(doc["images"]) != set(TARGETS)
    ):
        raise Stop("Повреждён комплект показа. Распакуйте его заново.")
    for name in sorted({"compose.lab.yaml", "launch.py"} if stopping else expected):
        if digest(pack / name) != doc["files"][name]:
            raise Stop("Контрольная сумма файла не совпала. Распакуйте доверенный комплект заново.")
    return doc


def load_images(
    pack: Path, doc: dict[str, Any], *, reload_verified: bool = False
) -> dict[str, str]:
    machine = architecture()
    if doc["architecture"] != machine:
        raise Stop("Нужен комплект для архитектуры Docker " + machine + ".")
    names = {target: tag(machine, target, signature) for target, signature in doc["images"].items()}
    incomplete = False
    for target, alias in names.items():
        local = identity(alias)
        if local is None:
            incomplete = True
        elif local != doc["images"][target]:
            raise Stop("Локальная метка занята другим образом. Перезапись отменена.")
    if incomplete or reload_verified:
        print("Загружаю образы из локального архива…", flush=True)
        docker("image", "load", "--input", str(pack / "images.tar.gz"), timeout=420)
        if any(identity(name) != doc["images"][target] for target, name in names.items()):
            raise Stop("Проверка состава загруженных образов не прошла.")
    return names


def private_file(path: Path) -> bytes:
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_uid != os.getuid()
        or stat.S_IMODE(path.stat().st_mode) & 0o077
    ):
        raise Stop("Проверьте права на закрытые файлы стенда. Чтение разрешено только владельцу.")
    if path.stat().st_size > 131072:
        raise Stop("Некорректный объём файла стенда.")
    return path.read_bytes()


def write(path: Path, data: str, *, replace: bool = False) -> None:
    temp = path.with_name(".writing-" + secrets.token_hex(16))
    with temp.open("x", encoding="utf-8") as file:
        temp.chmod(0o600)
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    try:
        if replace:
            if path.is_symlink():
                raise Stop("Нельзя заменять ссылку в папке демонстрации.")
            temp.replace(path)
        else:
            os.link(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def validate_root(root: Path) -> None:
    if (
        not root.is_dir()
        or root.is_symlink()
        or root.stat().st_uid != os.getuid()
        or stat.S_IMODE(root.stat().st_mode) & 0o077
    ):
        raise Stop("Выберите отдельный закрытый каталог своего пользователя с правами 700.")
    if any(c in str(root.resolve()) for c in "\n\r:,"):
        raise Stop("В пути не должно быть переноса строки, двоеточия или запятой.")


def session(root: Path, create: bool) -> str:
    if not root.exists() and create:
        root.mkdir(mode=0o700, parents=True)
    validate_root(root)
    file = root / "project"
    if not file.exists() and create and not any(root.iterdir()):
        write(file, "nd-preview-" + secrets.token_hex(12))
    if not file.exists():
        raise Stop("В этом каталоге нет проекта показа. Выберите новый каталог для запуска.")
    name = private_file(file).decode("ascii")
    if not re.fullmatch("nd-preview-[a-f0-9]{24}", name):
        raise Stop("Проверьте идентификатор стенда.")
    return name


def project(root: Path, ref: str) -> None:
    lab = root / "lab"
    if lab.is_symlink():
        raise Stop("Папка стенда не может быть ссылкой.")
    if not lab.exists():
        subnet = f"10.{secrets.randbelow(256)}.{secrets.randbelow(256)}.0/24"
        docker(
            "run",
            "--rm",
            "--network",
            "none",
            "--pull",
            "never",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--mount",
            f"type=bind,src={root.resolve()},dst=/state",
            ref,
            "python",
            "-m",
            "deploy.prepare",
            "--root",
            "/state/lab",
            "--subnet",
            subnet,
        )
    for folder in (lab, lab / "private", lab / "keys"):
        validate_root(folder)
    for name in (
        "owner",
        "alpha",
        "beta",
        "vault",
        "nd_api",
        "nd_delivery",
        "metrics",
        "east",
        "west",
        "witnesses",
    ):
        private_file(lab / "keys" / name)


def environment(root: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ND_", "COMPOSE_"))}
    env.update(
        ND_UID=str(os.getuid()),
        ND_GID=str(os.getgid()),
        ND_LAB=str((root / "lab").resolve()),
        COMPOSE_DISABLE_ENV_FILE="1",
    )
    return env


def networks(root: Path) -> dict[str, Any]:
    import ipaddress

    path = root / "lab" / "networks.json"
    layout = json.loads(private_file(path))
    networks = layout["networks"]
    first = networks["cabin-port"]["ipam"]["config"][0]["subnet"]
    subnet = ipaddress.IPv4Network(first)
    if subnet.prefixlen != 28 or int(subnet.network_address) >> 24 != 10:
        raise Stop("Проверьте частную сеть показа.")
    blocks = subnet.supernet(new_prefix=24).subnets(new_prefix=28)
    expected = {
        name: {"ipam": {"config": [{"subnet": str(next(blocks))}]}}
        for name in ("cabin-port", "alpha-port", "beta-port", "database", "probes")
    }
    if networks != expected:
        raise Stop("Неизвестная схема локальной сети.")
    return expected


def overlay(root: Path, names: dict[str, str]) -> Path:
    options: dict[str, dict[str, Any]] = {
        name: {"image": names[target], "pull_policy": "never", "restart": "no"}
        for name, target in SERVICES.items()
    }
    options["provision"]["environment"] = {"ND_PREVIEW": "synthetic"}
    output = root / "runtime.json"
    write(output, json.dumps({"services": options, "networks": networks(root)}), replace=True)
    return output


def compose(pack: Path, root: Path, name: str, *args: str) -> str:
    return docker(
        "compose",
        "--project-name",
        name,
        "-f",
        str(pack / "compose.lab.yaml"),
        "-f",
        str(root / "runtime.json"),
        *args,
        env=environment(root),
        timeout=200,
    )


def free_ports() -> None:
    for port in PORTS:
        with socket.socket() as test:
            try:
                test.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                test.bind(("127.0.0.1", port))
            except OSError:
                raise Stop(
                    f"Локальный порт {port} занят. Остановите службу, которая использует этот порт."
                ) from None


def request(port: int, path: str) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET" if port == 8710 else "HEAD", path)
        with conn.getresponse() as response:
            return (
                response.status,
                {name.lower(): value for name, value in response.getheaders()},
                response.read(98304),
            )
    finally:
        conn.close()


def available(root: Path) -> bool:
    try:
        expected = str(UUID(private_file(root / "lab" / "private" / "installation").decode()))
        status, _, raw = request(8710, "/install/company.json")
        data = json.loads(raw)
        if (
            status != 200
            or data["installation"] != expected
            or data["site"]
            != {
                "organization": "lab",
                "format": "site.v1",
                "service": "http://127.0.0.1:8710",
                "alpha": "http://127.0.0.1:8711",
                "beta": "http://127.0.0.1:8712",
            }
        ):
            return False
        if request(8710, "/health/ready")[0] != 200:
            return False
        for port in PORTS[1:]:
            status, headers, _ = request(port, "/v1/ping")
            if (
                status != 204
                or headers.get("x-nd-alpha") != "up"
                or headers.get("x-nd-beta") != "up"
                or not time.time() < int(headers.get("x-nd-until", "0")) <= time.time() + 60
            ):
                return False
        return True
    except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
        return False


def desk(pack: Path, root: Path) -> Path:
    raw = json.loads(private_file(root / "lab" / "private" / "staff.json"))
    entries = {}
    for role in ROLES:
        user = raw[role]
        if (
            user.get("organization") != "lab"
            or user["role"] != role
            or user["login"] != role
            or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", user["credential"])
            or not re.fullmatch("[A-Z2-7]{32}", user["factor"])
        ):
            raise Stop("Не удалось определить учётную запись демонстрации.")
        entries[role] = {
            "key": user["credential"],
            "seed": base64.b64encode(base64.b32decode(user["factor"])).decode(),
        }
    nonce = secrets.token_urlsafe(24)
    contents = (pack / "desk.html").read_text(encoding="utf-8").replace("ND_NONCE", nonce)
    contents = contents.replace("ND_DISPLAY", (pack / "desk.css").read_text(encoding="utf-8"))
    script = (pack / "desk.js").read_text(encoding="utf-8").replace("ND_BOOK", json.dumps(entries))
    page = root / "NetDoctor.html"
    write(page, contents.replace("ND_LOGIC", script), replace=True)
    return page


def control(pack: Path, root: Path, action: str, show: bool) -> None:
    engine()
    key = session(root, action == "start")
    running = docker("ps", "-q", "--filter", "label=com.docker.compose.project=" + key)
    if action == "status":
        if not running:
            print("Демонстрация остановлена. Данные сохранены.")
            return
        if not available(root):
            raise Stop("Не удалось подтвердить организацию или ответы точек. Повторите запуск.")
        print("Кабинет и обе точки готовы. Сеанс находится на этом компьютере.")
        return
    if action == "start" and not running:
        free_ports()
    doc = verify(pack, stopping=action == "stop")
    names = {
        target: tag(doc["architecture"], target, signature)
        for target, signature in doc["images"].items()
    }
    if action == "start":
        if not running:
            names = load_images(pack, doc)
        elif not available(root):
            raise Stop(
                "Стенд ещё запускается или состояние изменилось. Проверьте его и при необходимости остановите."
            )
        if (root / "lab" / "private" / "installation").exists() and not docker(
            "volume", "ls", "--filter", "label=com.docker.compose.project=" + key, "-q"
        ):
            raise Stop(
                "Том сохранённого стенда отсутствует. Для нового показа выберите новый каталог."
            )
        if not running:
            project(root, names["preview"])
    if action == "stop":
        if (root / "lab").is_dir():
            overlay(root, names)
            compose(pack, root, key, "down", "--timeout", "15")
        (root / "NetDoctor.html").unlink(missing_ok=True)
        print("Демонстрация остановлена. Учебная база и настройки сохранены.")
        return
    if not running:
        overlay(root, names)
        print("Запускаю кабинет, базу и контрольные узлы…", flush=True)
        try:
            compose(
                pack,
                root,
                key,
                "up",
                "--detach",
                "--no-build",
                "--pull",
                "never",
                "--wait",
                "--wait-timeout",
                "120",
            )
        except (Stop, subprocess.TimeoutExpired):
            compose(pack, root, key, "down", "--timeout", "15")
            raise
        for _ in range(45):
            if available(root):
                break
            time.sleep(1)
        else:
            compose(pack, root, key, "down", "--timeout", "15")
            raise Stop(
                "Узлы или база пока не готовы. Состояние сохранено, попробуйте повторить запуск."
            )
    page = desk(pack, root)
    print("Готово. Панель четырёх ролей находится только на вашем компьютере.")
    print("Откройте локально", page)
    print("Не передавайте эту страницу. Она содержит данные входа учебного стенда.")
    if show:
        webbrowser.open(page.as_uri(), new=2)


def main() -> None:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="Локальный показ NetDoctor")
    parser.add_argument("action", choices=("start", "stop", "status"), default="start", nargs="?")
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--state", type=Path)
    args = parser.parse_args()
    default = Path.home() / (
        "Library/Application Support/NetDoctor Preview"
        if sys.platform == "darwin"
        else ".local/share/netdoctor-preview"
    )
    root = (args.state or default).absolute()
    try:
        if os.name != "posix":
            raise Stop("Используйте macOS или Linux.")
        import fcntl

        session(root, args.action == "start")
        with (root / "project").open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            control(BASE, root, args.action, not args.no_open)
    except BlockingIOError:
        raise SystemExit("Дождитесь завершения предыдущей команды.") from None
    except Stop as error:
        raise SystemExit(str(error)) from None
    except subprocess.TimeoutExpired:
        raise SystemExit(
            "Нет ответа от Docker. Проверьте его состояние и повторите команду."
        ) from None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise SystemExit(
            "Проверьте комплект, доступ к личному каталогу и свободное место."
        ) from None


if __name__ == "__main__":
    main()
