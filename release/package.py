import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from common.files import private, protected
from common.publication import SUFFIXES
from common.publication import name as installer_name
from release.paths import inspect
from release.windows_sign import Publisher

SUPPORTED = set(SUFFIXES)


def signing_key(path: Path) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(protected(path, 32))


def initialize(destination: Path) -> None:
    key = Ed25519PrivateKey.generate()
    private(destination, key.private_bytes_raw())
    private(destination.with_suffix(".hex"), key.public_key().public_bytes_raw().hex().encode())


def validate_pe(path: Path) -> bool:
    data = path.read_bytes()
    if not data.startswith(b"MZ") or len(data) < 64:
        raise ValueError("Ожидается исполняемый файл Windows")
    offset = int.from_bytes(data[60:64], "little")
    if data[offset : offset + 6] != b"PE\0\0\x64\x86":
        raise ValueError("Не та архитектура Windows")
    return b"webview2loader.dll\0" in data.lower()


def attest(path: Path, target: str, channel: str) -> None:
    if target.startswith("macos-"):
        architecture = "arm64" if target == "macos-aarch64" else "x86_64"
        subprocess.run(
            ["lipo", path / "Contents/MacOS/netdoctor-desktop", "-verify_arch", architecture],
            check=True,
        )
        subprocess.run(["codesign", "--verify", "--strict", "--deep", path], check=True)
        if channel == "stable":
            subprocess.run(["spctl", "--assess", "--type", "execute", path], check=True)
    elif channel == "stable" and path.suffix.lower() == ".exe":
        Publisher.load().verify(path)
    elif channel == "stable":
        subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "if ((Get-AuthenticodeSignature -LiteralPath $env:ND_PACKAGE).Status -ne 'Valid') {exit 1}",
            ],
            check=True,
            env={**os.environ, "ND_PACKAGE": str(path.resolve())},
        )


def package(
    source: Path,
    destination: Path,
    key_file: Path,
    revision: int,
    target: str,
    channel: str,
    percent: int,
    version: str,
) -> None:
    if (
        target not in SUPPORTED
        or channel not in {"test", "stable"}
        or not 0 <= percent <= 100
        or revision <= 0
    ):
        raise ValueError("Недопустимая версия или группа")
    if destination.exists() or source.is_symlink() or key_file.is_symlink():
        raise ValueError("Нужны новый каталог и обычные файлы")
    installer_name(target, version)
    key = signing_key(key_file)
    destination.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        folder = Path(tmp) / "candidate"
        payload = folder / "payload"
        payload.mkdir(parents=True)
        if target.startswith("macos-"):
            copied = payload / "NetDoctor.app"
            if any(path.is_symlink() for path in source.rglob("*")):
                raise ValueError("В составе поставки есть ссылка")
            shutil.copytree(source, copied)
        else:
            copied = payload / "netdoctor-desktop.exe"
            if validate_pe(source):
                loader = source.with_name("WebView2Loader.dll")
                if loader.is_symlink():
                    raise ValueError("Ожидается обычный файл WebView2Loader")
                validate_pe(loader)
                shutil.copy2(loader, payload / loader.name)
                attest(payload / loader.name, target, channel)
            shutil.copy2(source, copied)
        attest(copied, target, channel)
        files = {}
        for path in sorted(payload.rglob("*")):
            if path.is_file():
                inspect(path)
                with path.open("rb") as stream:
                    files[path.relative_to(folder).as_posix()] = hashlib.file_digest(
                        stream, "sha256"
                    ).hexdigest()
        manifest = {
            "schema": "application.v1",
            "version": version,
            "revision": revision,
            "target": target,
            "profile_schema": 3,
            "percent": percent,
            "channel": channel,
            "files": files,
        }
        content = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        (folder / "manifest.json").write_bytes(content)
        (folder / "manifest.sig").write_bytes(key.sign(content))
        folder.rename(destination)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--init", action="store_true")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--dest", type=Path)
    parser.add_argument("--revision", type=int)
    parser.add_argument("--target", choices=sorted(SUPPORTED))
    parser.add_argument("--channel", choices=["test", "stable"], default="test")
    parser.add_argument("--percent", type=int, default=100)
    parser.add_argument("--version", default="0.2.0")
    args = parser.parse_args()
    if args.init:
        initialize(args.key)
        return
    if not all((args.source, args.dest, args.revision, args.target)):
        parser.error("Нужны исходная сборка, каталог результата, номер и платформа")
    package(
        args.source,
        args.dest,
        args.key,
        args.revision,
        args.target,
        args.channel,
        args.percent,
        args.version,
    )


if __name__ == "__main__":
    main()
