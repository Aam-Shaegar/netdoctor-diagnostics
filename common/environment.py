import os
from urllib.parse import urlsplit


def managed() -> bool:
    mode = os.getenv("ND_ENV", "development")
    if mode not in {"development", "staging", "production"}:
        raise ValueError("Недопустимое окружение NetDoctor")
    return mode != "development"


def enforce_https(value: str) -> None:
    config = urlsplit(value)
    if managed() and (
        config.scheme != "https"
        or not config.hostname
        or config.hostname in {"localhost", "127.0.0.1", "::1"}
    ):
        raise ValueError("Вне разработки нужен согласованный удалённый HTTPS origin")
