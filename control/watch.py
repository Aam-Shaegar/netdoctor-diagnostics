import argparse
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from common.environment import enforce_https
from common.files import secret


def origin(value: str) -> str:
    url = urlsplit(value)
    local = url.hostname in {"localhost", "127.0.0.1", "::1"}
    if (
        not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
        or url.path not in ("", "/")
        or not (url.scheme == "https" or (local and url.scheme == "http"))
    ):
        raise ValueError("Нужен адрес согласованного узла")
    enforce_https(value)
    return value.rstrip("/")


def ok(http: httpx.Client, host: str) -> bool:
    try:
        return http.head(host + "/v1/ping").status_code == 204
    except httpx.TransportError:
        return False


def poll(http: httpx.Client, targets: tuple[str, str], site: str, key: str) -> int:
    alpha, beta = [ok(http, host) for host in targets]
    payload = {"site": site, "at": int(time.time()), "alpha": alpha, "beta": beta}
    delivered = 0
    for host in targets:
        try:
            reply = http.post(
                host + "/internal/v1/witness",
                headers={"Authorization": f"Bearer {key}"},
                json=payload,
            )
        except httpx.TransportError:
            continue
        if reply.status_code == 204:
            delivered += 1
        elif reply.status_code in {401, 403, 422}:
            raise RuntimeError("Узел отклонил параметры площадки")
    return delivered


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--alpha", required=True, type=origin)
    parser.add_argument("--beta", required=True, type=origin)
    parser.add_argument("--site", required=True)
    parser.add_argument("--key-file", required=True, type=Path)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if args.alpha == args.beta:
        parser.error("Нужны два разных узла")
    with httpx.Client(timeout=2, trust_env=False, follow_redirects=False) as http:
        while True:
            count = poll(
                http, (args.alpha, args.beta), args.site, secret(args.key_file).decode("ascii")
            )
            if args.once:
                raise SystemExit(0 if count else 1)
            if not count:
                print("Нет связи с контрольными узлами", flush=True)
            time.sleep(15)


if __name__ == "__main__":
    main()
