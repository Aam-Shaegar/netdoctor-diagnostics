import argparse
import json
import subprocess
import tempfile
from dataclasses import asdict
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from common.publication import MAX_INSTALLER, Artifact, Publication, read
from release.package import attest, signing_key


def validate_installer(path: Path, data: bytes, target: str, channel: str) -> None:
    if target.startswith("macos-"):
        if len(data) < 512 or data[-512:-508] != b"koly":
            raise ValueError("Нужен образ UDIF")
        if channel == "stable":
            subprocess.run(["codesign", "--verify", "--strict", path], check=True)
            subprocess.run(
                [
                    "spctl",
                    "--assess",
                    "--type",
                    "open",
                    "--context",
                    "context:primary-signature",
                    path,
                ],
                check=True,
            )
    else:
        if not data.startswith(b"MZ") or b"NullsoftInst" not in data:
            raise ValueError("Нужен установщик NSIS")
        attest(path, target, channel)


def publish(
    files: dict[str, Path],
    root: Path,
    key: Ed25519PrivateKey,
    publisher: str,
    channel: str,
    version: str,
) -> Publication:
    if root.exists() or root.is_symlink():
        raise ValueError("Каталог уже существует")
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        destination = Path(temp) / "catalog"
        destination.mkdir()
        entries = []
        for target, path in sorted(files.items()):
            data = read(path, MAX_INSTALLER)
            artifact = Artifact.describe(target, version, data)
            copied = destination / artifact.file
            copied.write_bytes(data)
            validate_installer(copied, data, target, channel)
            entries.append(artifact)
        return _seal(destination, root, key, publisher, channel, version, entries)


def _seal(
    destination: Path,
    root: Path,
    key: Ed25519PrivateKey,
    publisher: str,
    channel: str,
    version: str,
    entries: list[Artifact],
) -> Publication:
    raw = json.dumps(
        {
            "schema": "installer.v1",
            "publisher": publisher,
            "version": version,
            "channel": channel,
            "artifacts": [asdict(item) for item in entries],
        },
        sort_keys=True,
        ensure_ascii=False,
        indent=2,
    ).encode()
    (destination / "catalog.json").write_bytes(raw)
    (destination / "catalog.sig").write_bytes(key.sign(raw))
    verified = Publication.open(
        destination, key.public_key().public_bytes_raw().hex(), allow_test=channel == "test"
    )
    destination.rename(root)
    return verified


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--key", type=Path)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--channel", choices=["test", "stable"], default="test")
    parser.add_argument("--publisher")
    parser.add_argument("--version", default="0.2.0")
    parser.add_argument("--file", action="append", nargs=2, metavar=("TARGET", "PATH"))
    args = parser.parse_args()
    if args.verify:
        catalog = Publication.open(
            args.root, args.verify.read_text().strip(), allow_test=args.channel == "test"
        )
    else:
        if not args.key or not args.publisher or not args.file:
            parser.error("Нужны ключ издателя, его название и файлы")
        paths = {target: Path(path) for target, path in args.file}
        if len(paths) != len(args.file):
            parser.error("Платформы должны различаться")
        catalog = publish(
            paths, args.root, signing_key(args.key), args.publisher, args.channel, args.version
        )
    print(catalog.version, catalog.channel, catalog.fingerprint)
    for artifact in catalog.artifacts:
        print(artifact.sha256, artifact.file)


if __name__ == "__main__":
    main()
