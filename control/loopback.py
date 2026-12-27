import argparse
import os
import socket
import subprocess
import sys

import uvicorn

APPLICATIONS = {"point": "control.point:create_app", "cabinet": "server.app:factory"}


def start(name: str, port: int, env: dict[str, str]) -> subprocess.Popen[bytes]:
    target = APPLICATIONS[name]
    if os.name == "nt":
        return subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                target,
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--no-proxy-headers",
                "--no-access-log",
                "--log-level",
                "warning",
            ],
            env=env,
        )
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen(128)
        descriptor = listener.fileno()
        return subprocess.Popen(
            [sys.executable, "-m", "control.loopback", name, str(descriptor)],
            env=env,
            pass_fds=(descriptor,),
            start_new_session=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("component", choices=APPLICATIONS)
    parser.add_argument("descriptor", type=int)
    args = parser.parse_args()
    with socket.socket(fileno=args.descriptor) as listener:
        if listener.family != socket.AF_INET or listener.getsockname()[0] != "127.0.0.1":
            raise ValueError("Разрешён только локальный порт")
        config = uvicorn.Config(
            APPLICATIONS[args.component],
            factory=True,
            access_log=False,
            proxy_headers=False,
            log_level="warning",
            limit_concurrency=128,
        )
        uvicorn.Server(config).run(sockets=[listener])


if __name__ == "__main__":
    main()
