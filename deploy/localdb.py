import os
import re
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def binary(name: str) -> Path:
    return Path(subprocess.check_output(["pg_config", "--bindir"], text=True).strip()) / name


def invoke(env: dict[str, str], tool: str, *args: str | Path) -> None:
    subprocess.run(
        [binary(tool), *args], check=True, env=env, stdout=subprocess.DEVNULL, timeout=90
    )


@contextmanager
def cluster(
    path: Path, *, restore: bool = False, archive: Path | None = None
) -> Iterator[dict[str, str]]:
    if not re.fullmatch(r"/(?:private/)?tmp/nd-[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)?", str(path)):
        raise ValueError("Для тестовой базы нужен закрытый временный каталог")
    database = path / "data"
    socket = path / "socket"
    socket.mkdir(mode=0o700)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("PG") and not k.startswith("ND_DATABASE")
    }
    env.update(PGHOST=str(socket), PGPORT="55493", PGTZ="UTC")
    if not restore:
        invoke(
            env,
            "initdb",
            "-D",
            database,
            "--auth-local=peer",
            "--auth-host=reject",
            "--encoding=UTF8",
            "--locale=C",
        )
    options = f"-h '' -p 55493 -k '{socket}' -c timezone=UTC -c log_min_error_statement=panic"
    if archive:
        if archive != path / "archive" or restore:
            raise ValueError("Задайте собственный каталог архива нового кластера")
        archive.mkdir(mode=0o700)
        options += f" -c archive_mode=on -c archive_library=basic_archive -c basic_archive.archive_directory={archive}"
    invoke(env, "pg_ctl", "-D", database, "-l", path / "server.txt", "-o", options, "-w", "start")
    try:
        if not restore:
            invoke(env, "createdb", "netdoctor_test")
        yield {**env, "ND_TEST_DATABASE_URL": "dbname=netdoctor_test"}
    finally:
        invoke(env, "pg_ctl", "-D", database, "-m", "fast", "-w", "stop")
