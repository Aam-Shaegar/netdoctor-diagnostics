import argparse
import os
import secrets
import signal
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path

import httpx
import psycopg
from cryptography.fernet import Fernet
from psycopg.conninfo import make_conninfo

from common.files import private
from common.site import Site
from control.lab import HOSTS, points, publish, stop
from control.loopback import start
from deploy.localdb import cluster
from server.adapters import Vault
from server.database import migrate
from server.domain import Role
from server.lifecycle import onboard

ORIGIN = "http://127.0.0.1:8710"
ROOT = Path(__file__).resolve().parents[1]


def configure(path: Path, env: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    dsn = make_conninfo(env["ND_TEST_DATABASE_URL"], host=env["PGHOST"], port=env["PGPORT"])
    vault = Fernet.generate_key()
    private(path / "keys/vault", vault)
    private(path / "keys/metrics", secrets.token_urlsafe(36).encode())
    migrate(dsn)
    with psycopg.connect(dsn, connect_timeout=3) as conn:
        conn.execute((ROOT / "deploy/roles.sql").read_text())
    onboard(
        dsn, Vault(vault), "lab", {role.value: role for role in Role}, path / "private/staff.json"
    )
    site = Site(format="site.v1", organization="lab", service=ORIGIN, alpha=HOSTS[0], beta=HOSTS[1])
    site_file = path / "site.json"
    site_file.write_text(site.model_dump_json())
    api = {
        "ND_SITE_FILE": str(site_file),
        **env,
        "ND_DATABASE_URL": make_conninfo(dsn, options="-c role=nd_api"),
        "ND_VAULT_FILE": str(path / "keys/vault"),
        "ND_METRICS_FILE": str(path / "keys/metrics"),
        "ND_WEB_POINT": HOSTS[0],
    }
    worker = {**env, "ND_DATABASE_URL": make_conninfo(dsn, options="-c role=nd_delivery")}
    return api, worker


def ready(http: httpx.Client, children: list[subprocess.Popen[bytes]]) -> None:
    for _ in range(120):
        if any(child.poll() is not None for child in children):
            raise RuntimeError("Один из процессов стенда завершился")
        try:
            if http.get(ORIGIN + "/health/ready").is_success:
                for page in ("portal", "install"):
                    http.get(ORIGIN + "/" + page + "/").raise_for_status()
                return
        except httpx.TransportError:
            pass
        time.sleep(0.1)
    raise TimeoutError("Стенд не отвечает")


@contextmanager
def serve(
    path: Path, catalog: Path | None, public: Path | None
) -> Iterator[tuple[list[subprocess.Popen[bytes]], dict[str, str]]]:
    with cluster(path) as env, ExitStack() as stack:
        api, worker = configure(path, env)
        if catalog and public:
            api.update(
                ND_PUBLICATION_DIR=str(catalog),
                ND_PUBLICATION_KEY=public.read_text().strip(),
                ND_ALLOW_TEST_DOWNLOADS="1",
            )
        processes, keys = stack.enter_context(
            points((8711, 8712), env={"ND_INSTALL_ORIGIN": ORIGIN})
        )
        cabinet = start("cabinet", 8710, api)
        stack.callback(stop, cabinet)
        command = [sys.executable, "-m", "server.worker"]
        subprocess.run(
            [*command, "--once"], check=True, timeout=16, env=worker, stdout=subprocess.DEVNULL
        )
        delivery = subprocess.Popen(
            command, env=worker, start_new_session=True, stdout=subprocess.DEVNULL
        )
        stack.callback(stop, delivery)
        yield [*processes, cabinet, delivery], keys


def main() -> None:
    parser = argparse.ArgumentParser(description="Временный стенд на этом компьютере")
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--public", type=Path)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    if bool(args.catalog) != bool(args.public):
        parser.error("Укажите вместе каталог и открытый ключ")
    if os.name != "posix":
        parser.error("Для локального стенда нужен macOS или Linux. На Windows используйте Compose")
    if not all(
        (ROOT / "dist" / page / file).is_file()
        for page in ("portal", "install")
        for file in ("index.html", "app.js", "app.css")
    ):
        parser.error("Сначала выполните npm run build")
    for name in tuple(os.environ):
        if name.startswith(("ND_", "PG", "UVICORN_")):
            del os.environ[name]
    done = threading.Event()
    for event in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(event, lambda *_: done.set())
    with (
        tempfile.TemporaryDirectory(dir="/tmp", prefix="nd-lab-") as directory,
        serve(Path(directory), args.catalog, args.public) as (children, witnesses),
        httpx.Client(timeout=2, trust_env=False) as http,
    ):
        ready(http, children)
        publish(http, witnesses, HOSTS)
        print("Готов временный стенд NetDoctor. Используйте только учебные данные.")
        print("Кабинет", ORIGIN + "/portal/")
        print("Сайт установки", ORIGIN + "/install/")
        print("Для входа в lab откройте локально закрытый файл с данными роли agent.")
        print(Path(directory) / "private/staff.json")
        print("Остановка и удаление стенда по Ctrl+C. История приложения сохранится.", flush=True)
        if args.open:
            webbrowser.open(ORIGIN + "/portal/", new=2)
        while not done.wait(15):
            ready(http, children)
            publish(http, witnesses, HOSTS)
    print("Стенд остановлен. Временная база и доступы удалены.")


if __name__ == "__main__":
    try:
        main()
    except OSError as exc:
        raise SystemExit(
            "Проверьте pg_config, каталог и порты 8710–8712. Код ОС " + str(exc.errno)
        ) from None
    except (RuntimeError, ValueError, httpx.HTTPError, subprocess.SubprocessError, psycopg.Error):
        raise SystemExit(
            "Не удалось запустить или поддержать стенд. Проверьте PostgreSQL, сборку сайта и параметры каталога."
        ) from None
