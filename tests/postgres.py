import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def cluster(path: Path):
    bin_dir = Path(subprocess.check_output(["pg_config", "--bindir"], text=True).strip())
    database = path / "data"
    socket = path / "socket"
    socket.mkdir(mode=0o700)
    env = {**os.environ, "PGHOST": str(socket), "PGPORT": "55493", "PGTZ": "UTC"}
    for name in ("PGUSER", "PGDATABASE", "PGSERVICE", "PGOPTIONS", "PGPASSWORD", "PGHOSTADDR"):
        env.pop(name, None)

    def invoke(tool, *args):
        subprocess.run([bin_dir / tool, *args], check=True, env=env, stdout=subprocess.DEVNULL)

    invoke(
        "initdb",
        "-D",
        database,
        "--auth-local=peer",
        "--auth-host=reject",
        "--encoding=UTF8",
        "--locale=C",
    )
    options = f"-h '' -p 55493 -k '{socket}' -c timezone=UTC -c log_min_error_statement=panic"
    invoke("pg_ctl", "-D", database, "-l", path / "server.txt", "-o", options, "-w", "start")
    try:
        invoke("createdb", "netdoctor_test")
        yield {**env, "ND_TEST_DATABASE_URL": "dbname=netdoctor_test"}
    finally:
        invoke("pg_ctl", "-D", database, "-m", "fast", "-w", "stop")


def main():
    with (
        tempfile.TemporaryDirectory(dir="/tmp", prefix="nd-pg-") as directory,
        cluster(Path(directory)) as env,
    ):
        for arguments in (["pytest", "-q"], ["tests.live"], ["tests.portal"], ["tests.install"]):
            subprocess.run([sys.executable, "-m", *arguments], check=True, env=env)


if __name__ == "__main__":
    main()
