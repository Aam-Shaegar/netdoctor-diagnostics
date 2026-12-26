import argparse
import io
import re
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath

DENIED = re.compile(
    r"(?i)(^|/)(?:\.env[^/]*|\.DS_Store|\.git|\.idea|\.vscode|node_modules|\.venv\w*|"
    r"__pycache__|\.?\w*cache|dist|target|build|logs?|coverage|reports?|artifacts|"
    r"models|datasets?|dumps?|secrets?|backups?|tmp|sessions?|screenshots?)(/|$)|"
    r"\.(?:key|pem|cer|crt|pfx|p12|onnx|pt|ckpt|csv|jsonl|parquet|npy|npz|dump|bak|"
    r"db\S*|sqlite\S*|pyc|log|tmp|zip|gz|tar|dmg|app|msi|exe|ico|png|jpe?g|har|trace)$"
)
SENSITIVE = re.compile(
    r"-----BEGIN (?:\w+ )*PRIVATE KEY|(?:gh[pousr]_|github_pat_)[a-zA-Z0-9_]{20,}|"
    r"AKIA[A-Z0-9]{16}|(?i:bearer\s+[a-z0-9._-]{16,})|"
    r"(?i:(?:password|secret|api_key|token|bssid|ssid|line_id|grant_code)"
    r"""["']?\s*[:=]\s*["'][a-zA-Z0-9+/_.=-]{8,}["'])|"""
    r"://[^/@\s]+:[^/@\s]+@|(?i:\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b)|"
    r"/Users/[\w.-]+/|[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)
ADDRESS = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
LIMIT = 2_000_000


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args])


def validate(name: str, data: bytes) -> None:
    if DENIED.search(name) or ".." in PurePosixPath(name).parts or name.startswith("/"):
        raise ValueError("запрещённое имя")
    if len(data) > LIMIT or b"\0" in data:
        raise ValueError("двоичный или слишком большой файл")
    source = data.decode("utf-8")
    if SENSITIVE.search(source):
        raise ValueError("возможные закрытые данные")
    for address in ADDRESS.findall(source):
        if address not in {"127.0.0.1", "0.0.0.0"} and max(map(int, address.split("."))) <= 255:
            raise ValueError("возможный сетевой адрес")


def scan_tree(ref: str, seen: set[tuple[str, str]]) -> None:
    for entry in git("ls-tree", "-rz", ref).split(b"\0"):
        if not entry:
            continue
        meta, name = entry.decode().split("\t", 1)
        mode, kind, oid = meta.split()
        if (name, oid) in seen:
            continue
        if mode not in {"100644", "100755"} or kind != "blob":
            raise ValueError(f"{name}: запрещённая ссылка")
        try:
            validate(name, git("cat-file", "blob", oid))
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from exc
        seen.add((name, oid))


def scan_zip(data: bytes) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sum(item.file_size for item in archive.infolist()) > 40 * LIMIT:
            raise ValueError("превышен размер архива")
        for item in archive.infolist():
            if item.file_size > LIMIT or "\\" in item.filename or (item.external_attr >> 28) == 10:
                raise ValueError("недопустимый элемент архива")
            validate(item.filename, archive.read(item))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--history", action="store_true")
    parser.add_argument("--zip", type=Path)
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args()
    if args.install:
        hook = Path(git("rev-parse", "--git-path", "hooks/pre-commit").decode().strip())
        hook.parent.mkdir(exist_ok=True)
        content = '#!/bin/sh\nexec python3 tools/guard.py\n'
        if hook.exists() and hook.read_text() != content:
            raise ValueError("уже есть другой pre-commit")
        hook.write_text(content)
        hook.chmod(0o755)
    if args.zip:
        scan_zip(args.zip.read_bytes())
        print("Проверен архив исходников")
        return
    seen: set[tuple[str, str]] = set()
    scan_tree(git("write-tree").decode().strip(), seen)
    if args.history:
        for ref in git("rev-list", "--all").decode().splitlines():
            scan_tree(ref, seen)
            validate("commit", git("show", "-s", "--format=%B", ref))
        validate("tags", git("tag", "--format=%(contents)"))
    print(f"Проверено версий файлов: {len(seen)}")


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        sys.exit(str(error))
