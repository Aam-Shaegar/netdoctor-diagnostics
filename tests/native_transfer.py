import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

from common.files import private
from deploy.localdb import binary


def grant_user(root):
    if root.parent != Path(tempfile.gettempdir()) or not root.name.startswith("nd-transfer-"):
        raise ValueError("Разрешён только отдельный тестовый каталог")
    system = Path(os.environ["SYSTEMROOT"]) / "System32"
    identity = subprocess.check_output(
        [system / "whoami.exe", "/user", "/fo", "csv", "/nh"], timeout=10
    )
    match = re.fullmatch(rb'"[^"]+","(S-1-[0-9]+(?:-[0-9]+)+)"', identity.strip())
    if not match:
        raise RuntimeError("Не удалось определить пользователя тестового процесса")
    sid = match.group(1).decode("ascii")
    subprocess.run(
        [system / "icacls.exe", root, "/grant:r", f"*{sid}:(OI)(CI)F"],
        stdout=subprocess.DEVNULL,
        check=True,
        timeout=10,
    )


def verify():
    with tempfile.TemporaryDirectory(prefix="nd-transfer-") as work:
        root = Path(work)
        if sys.platform == "win32":
            grant_user(root)
        cluster = root / "data"
        credential = secrets.token_urlsafe(36)
        initial = root / "initial"
        private(initial, credential.encode())
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        access = root / "access"
        private(access, f"127.0.0.1:{port}:*:nd_owner:{credential}\n".encode())
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PG", "ND_"))}
        env.update(
            PGUSER="nd_owner",
            PGHOST="127.0.0.1",
            PGPORT=str(port),
            PGTZ="UTC",
            PGPASSFILE=str(access),
            PGCONNECT_TIMEOUT="5",
        )
        tools = os.environ.get("PGBIN") if sys.platform == "win32" else None

        def invoke(name, *args):
            program = Path(tools) / f"{name}.exe" if tools else binary(name)
            subprocess.run(
                [program, *args], env=env, stdout=subprocess.DEVNULL, check=True, timeout=90
            )

        invoke(
            "initdb",
            "-D",
            cluster,
            "--auth=scram-sha-256",
            "--username=nd_owner",
            f"--pwfile={initial}",
            "--encoding=UTF8",
            "--locale=C",
        )
        initial.unlink()
        options = f"-h 127.0.0.1 -p {port} -c timezone=UTC -c log_min_error_statement=panic"
        if sys.platform != "win32":
            options += " -c unix_socket_directories=''"
        invoke("pg_ctl", "-D", cluster, "-l", root / "database.txt", "-o", options, "-w", "start")
        try:
            invoke("createdb", "netdoctor_test")
            subprocess.run(
                [sys.executable, "-m", "tests.live"],
                check=True,
                timeout=150,
                env={
                    **env,
                    "ND_PROFILE": "release",
                    "ND_TEST_DATABASE_URL": "dbname=netdoctor_test",
                    "ND_TEST_CLUSTER": str(cluster),
                },
            )
        finally:
            invoke("pg_ctl", "-D", cluster, "-m", "fast", "-w", "stop")
        version = (cluster / "PG_VERSION").read_text().strip()
    return {
        "scenario": "ND-08",
        "database": version,
        "profile": "release",
        "cleaned": not root.exists(),
    }


if __name__ == "__main__":
    print(json.dumps(verify()))
