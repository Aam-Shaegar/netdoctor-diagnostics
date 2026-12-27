import ipaddress
import json
import secrets
import subprocess
import tempfile
from pathlib import Path

from deploy.prepare import prepare
from tests.edges import check as verify_tls
from tests.images import ensure, images
from tests.lab import check as verify_lab


def main():
    for image in images().values():
        ensure(image)
    name = "netdoctor-" + secrets.token_hex(8)
    with tempfile.TemporaryDirectory() as work:
        root = Path(work) / "private-lab"
        pool = ipaddress.IPv4Network(((10 << 24) | (secrets.randbits(16) << 8), 24))
        prepare(root, str(pool))
        file = root / "compose.env"
        command = [
            "docker",
            "compose",
            "-p",
            name,
            "-f",
            "deploy/compose.lab.yaml",
            "-f",
            root / "networks.json",
            "--env-file",
            file,
        ]
        if subprocess.check_output([*command, "ps", "--all", "-q"]).strip():
            raise RuntimeError("Выделенный проект уже занят")
        ready = ["--detach", "--wait", "--wait-timeout", "120"]
        try:
            subprocess.run([*command, "up", "--build", *ready], check=True)
            print(json.dumps(verify_lab(root, False)), flush=True)
            verify_tls(name, file)
            subprocess.run([*command, "stop", "--timeout", "15"], check=True)
            subprocess.run([*command, "up", "--no-build", *ready], check=True)
            print(json.dumps(verify_lab(root, True)), flush=True)
        finally:
            subprocess.run([*command, "down", "--volumes", "--rmi", "local"], check=True)


if __name__ == "__main__":
    main()
