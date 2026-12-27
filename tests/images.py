import re
import subprocess
import time
from pathlib import Path

IMAGE = re.compile(r"(node|python|postgres|caddy):[a-z0-9.-]+@sha256:[0-9a-f]{64}")
TRANSIENT = re.compile(
    rb"\b(?:502 Bad Gateway|503 Service Unavailable|504 Gateway Timeout|"
    rb"connection reset by peer|TLS handshake timeout|i/o timeout)\b",
    re.IGNORECASE,
)


def images():
    sources = {
        "Dockerfile": {"node", "python"},
        "compose.lab.yaml": {"postgres"},
        "compose.service.yaml": {"caddy"},
        "compose.point.yaml": {"caddy"},
    }
    result = {}
    for location, expected in sources.items():
        found = set()
        for word in Path("deploy", location).read_text().split():
            match = IMAGE.fullmatch(word)
            if match:
                name = match[1]
                if result.setdefault(name, word) != word:
                    raise ValueError(f"{name} закреплён в разных версиях")
                found.add(name)
        if found != expected:
            raise ValueError(f"Проверьте закреплённые версии в {location}")
    return result


def ensure(image):
    if not IMAGE.fullmatch(image):
        raise ValueError("Нужен образ стенда с точным идентификатором")
    inspect = subprocess.run(
        ["docker", "image", "inspect", image], check=False, capture_output=True, timeout=30
    )
    if inspect.returncode == 0:
        return
    for attempt in range(3):
        pull = subprocess.run(
            ["docker", "pull", "--quiet", image], check=False, capture_output=True, timeout=240
        )
        if pull.returncode == 0:
            return
        if attempt == 2 or not TRANSIENT.search(pull.stderr):
            raise RuntimeError(f"Не удалось загрузить {image}, код {pull.returncode}")
        delay = 5 * (2**attempt)
        print(f"Временный отказ реестра, повтор через {delay} с для {image}", flush=True)
        time.sleep(delay)
