import argparse
import json
import re
import ssl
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


def credentials(raw: str) -> tuple[str, str]:
    if not raw.startswith("{"):
        if len(raw) < 32:
            raise ValueError("Не указан ключ наблюдения")
        return raw, raw
    values = json.loads(raw)
    if (
        not isinstance(values, dict)
        or set(values) != {"alpha", "beta"}
        or not all(
            isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_-]{32,120}", v)
            for v in values.values()
        )
        or values["alpha"] == values["beta"]
    ):
        raise ValueError("Для каждой точки требуется свой ключ наблюдения")
    return values["alpha"], values["beta"]


def poll(http: httpx.Client, targets: tuple[str, str], site: str, key: str) -> int:
    alpha, beta = [ok(http, host) for host in targets]
    payload = {"site": site, "at": int(time.time()), "alpha": alpha, "beta": beta}
    delivered = 0
    for host, access in zip(targets, credentials(key), strict=True):
        try:
            reply = http.post(
                host + "/internal/v1/witness",
                headers={"Authorization": f"Bearer {access}"},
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
    parser.add_argument("--ca-file", type=Path)
    args = parser.parse_args()
    if args.alpha == args.beta:
        parser.error("Нужны два разных узла")
    verify = ssl.create_default_context(cafile=args.ca_file) if args.ca_file else True
    with httpx.Client(timeout=2, trust_env=False, follow_redirects=False, verify=verify) as http:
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
