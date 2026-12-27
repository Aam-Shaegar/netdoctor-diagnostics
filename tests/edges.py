import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path


def check(project, environment):
    if not re.fullmatch("netdoctor-[a-z0-9-]+", project):
        raise ValueError("Нужен собственный проект стенда NetDoctor")
    compose = [
        "docker",
        "compose",
        "-p",
        project,
        "--env-file",
        environment,
        "-f",
        "deploy/compose.lab.yaml",
    ]
    definition = Path("deploy/compose.service.yaml").read_text()
    image = re.search(r"caddy:[a-z0-9.-]+@sha256:[0-9a-f]{64}", definition)[0]
    with tempfile.TemporaryDirectory() as work:
        cert = Path(work) / "tls-cert"
        key = Path(work) / "tls-key"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "ec",
                "-pkeyopt",
                "ec_paramgen_curve:prime256v1",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=DNS:localhost",
                "-keyout",
                key,
                "-out",
                cert,
            ],
            check=True,
        )
        for group, component in (("service", "cabinet"), ("point", "alpha")):
            config = Path("deploy", group + ".Caddyfile").resolve()
            instance = subprocess.check_output(
                [*compose, "ps", "--status", "running", "-q", component], text=True
            ).strip()
            if not re.fullmatch("[0-9a-f]{12,64}", instance):
                raise ValueError("Нет одиночного запущенного сервиса стенда")
            identifier = subprocess.check_output(
                [
                    "docker",
                    "run",
                    "-d",
                    "--rm",
                    "--network",
                    "container:" + instance,
                    "--read-only",
                    "--user",
                    f"{os.getuid()}:{os.getgid()}",
                    "--cap-drop=ALL",
                    "--cap-add=NET_BIND_SERVICE",
                    "--security-opt",
                    "no-new-privileges",
                    "--tmpfs",
                    "/tmp:size=16m,mode=1777,noexec,nosuid",
                    "-e",
                    "ND_HOST=localhost",
                    "-e",
                    "ND_OBSERVERS=127.0.0.1 ::1",
                    "-e",
                    "XDG_CONFIG_HOME=/tmp",
                    "-e",
                    "XDG_DATA_HOME=/tmp",
                    "-v",
                    f"{config}:/etc/caddy/Caddyfile:ro",
                    "-v",
                    f"{work}:/run/secrets:ro",
                    image,
                    "caddy",
                    "run",
                    "--config",
                    "/etc/caddy/Caddyfile",
                    "--adapter",
                    "caddyfile",
                ],
                text=True,
            ).strip()
            try:
                program = Path("tests/edge_request.py").read_text()
                subprocess.run(
                    [*compose, "exec", "-T", component, "python", "-c", program, component],
                    input=cert.read_bytes(),
                    check=True,
                    timeout=18,
                )
            finally:
                subprocess.run(
                    ["docker", "stop", "--time", "3", identifier],
                    check=True,
                    stdout=subprocess.DEVNULL,
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--environment", required=True, type=Path)
    args = parser.parse_args()
    check(args.project, args.environment)
