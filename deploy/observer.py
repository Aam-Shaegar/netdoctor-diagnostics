import os
import time
from pathlib import Path

import httpx

from common.files import secret
from control.watch import poll


def main() -> None:
    site = os.environ["ND_OBSERVER_SITE"]
    if site not in {"east", "west"}:
        raise ValueError("Неизвестная площадка лаборатории")
    key = secret(Path("/run/secrets/witness")).decode("ascii")
    with httpx.Client(timeout=2, trust_env=False, follow_redirects=False) as http:
        while True:
            if not poll(http, ("http://alpha:8711", "http://beta:8711"), site, key):
                print("Лабораторные узлы недоступны", flush=True)
            time.sleep(15)


if __name__ == "__main__":
    main()
