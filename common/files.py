import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO


@contextmanager
def restricted_file(path: Path) -> Iterator[BinaryIO]:
    if path.is_symlink():
        raise ValueError("Недопустимая ссылка на ключ")
    options = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, options), "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or (info.st_mode & 0o077 and os.name != "nt"):
            raise ValueError("Файл ключа должен быть доступен только владельцу")
        yield source


def protected(path: Path, limit: int) -> bytes:
    with restricted_file(path) as source:
        data = source.read(limit + 1)
        if len(data) > limit or not data:
            raise ValueError("Неверный размер файла ключа")
        return data


def secret(path: Path) -> bytes:
    data = protected(path, 1_048_576).strip()
    if not data:
        raise ValueError("Ключ не может быть пустым")
    return data


def private(path: Path, value: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "wb") as target:
        target.write(value)
        target.flush()
        os.fsync(target.fileno())
