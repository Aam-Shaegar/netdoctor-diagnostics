import os
import stat
from pathlib import Path


def secret(path: Path) -> bytes:
    if path.is_symlink():
        raise ValueError("Недопустимая ссылка на ключ")
    options = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, options), "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or (info.st_mode & 0o077 and os.name != "nt"):
            raise ValueError("Файл ключа должен быть доступен только владельцу")
        data = source.read(1_048_577)
        if len(data) > 1_048_576 or not data.strip():
            raise ValueError("Неверный размер файла ключа")
        return data.strip()


def private(path: Path, value: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "wb") as target:
        target.write(value)
        target.flush()
        os.fsync(target.fileno())
