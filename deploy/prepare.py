import argparse
import json
import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet
from psycopg.conninfo import make_conninfo

from common.files import private


def prepare(root: Path) -> None:
    root = root.resolve()
    if any(letter in str(root) for letter in "'\n\r"):
        raise ValueError("В имени каталога не должно быть перевода строки или апострофа")
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name in ("keys", "private"):
        (root / name).mkdir(mode=0o700)
    keys = root / "keys"
    for label in ("owner", "alpha", "beta", "metrics"):
        private(keys / label, secrets.token_urlsafe(36).encode())
    private(keys / "vault", Fernet.generate_key())
    witnesses = {site: secrets.token_urlsafe(36) for site in ("east", "west")}
    for site, key in witnesses.items():
        private(keys / site, key.encode())
    private(keys / "witnesses", json.dumps(witnesses).encode())
    for name in ("nd_api", "nd_delivery"):
        dsn = make_conninfo(
            host="postgres",
            dbname="netdoctor",
            user="lab_" + name,
            password=secrets.token_urlsafe(36),
        )
        private(keys / name, dsn.encode())
    uid = os.getuid() if hasattr(os, "getuid") else 10001
    gid = os.getgid() if hasattr(os, "getgid") else 10001
    private(
        root / "compose.env",
        f"ND_LAB='{root}'\nND_UID={uid or 10001}\nND_GID={gid or 10001}\n".encode(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    prepare(parser.parse_args().root)
    print("Закрытые файлы созданы. Не добавляйте их в Git.")
