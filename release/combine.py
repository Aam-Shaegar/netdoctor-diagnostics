import argparse
import tempfile
from pathlib import Path

from common.publication import Publication, read
from release.catalog import _seal
from release.package import signing_key


def combine(
    *,
    macos: Path,
    macos_trust: Path,
    windows: Path,
    windows_trust: Path,
    key: Path,
    root: Path,
    publisher: str,
    version: str,
    channel: str,
) -> Publication:
    if root.exists() or root.is_symlink():
        raise ValueError("Для поставки нужен новый каталог")
    if (
        channel not in {"test", "stable"}
        or not publisher.isprintable()
        or publisher.strip() != publisher
        or not 1 <= len(publisher) <= 100
    ):
        raise ValueError("Укажите канал и точное имя издателя")
    if any(p.is_symlink() or not p.is_dir() for p in (macos, windows)):
        raise ValueError("Передайте два локальных каталога")
    sources = (macos.resolve(), windows.resolve())
    if any(x.is_relative_to(y) for x, y in (sources, sources[::-1])):
        raise ValueError("Для каждой платформы нужен отдельный каталог")
    if any(
        p.resolve().is_relative_to(folder)
        for p in (macos_trust, windows_trust, key, root)
        for folder in sources
    ):
        raise ValueError("Храните доверенные ключи и результат вне входящих каталогов")
    central = signing_key(key)
    trusted = {central.public_key().public_bytes_raw()}
    parts = (
        ("macos-aarch64", macos, macos_trust),
        ("windows-x86_64", windows, windows_trust),
    )
    verified = []
    for target, incoming, trust in parts:
        public = bytes.fromhex(read(trust, 128).decode("ascii").strip())
        if public in trusted:
            raise ValueError("Платформы и итоговый каталог требуют трёх разных ключей")
        trusted.add(public)
        part = Publication.open(incoming, public.hex(), allow_test=channel == "test")
        if (part.channel, part.version, part.publisher) != (channel, version, publisher):
            raise ValueError("Проверьте канал, версию и издателя обеих частей")
        if len(part.artifacts) != 1 or part.artifacts[0].target != target:
            raise ValueError(f"Ожидается один установщик {target}")
        verified.append(part)
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        destination = Path(temp) / "catalog"
        destination.mkdir()
        entries = []
        for part in verified:
            item = part.artifacts[0]
            (destination / item.file).write_bytes(part.contents[item.file])
            entries.append(item)
        return _seal(destination, root, central, publisher, channel, version, entries)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Собрать один каталог из двух подписанных поставок Windows и macOS"
    )
    for flag in ("macos", "macos-trust", "windows", "windows-trust", "key", "root"):
        parser.add_argument("--" + flag, type=Path, required=True)
    parser.add_argument("--publisher", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--channel", choices=["test", "stable"], required=True)
    result = combine(**vars(parser.parse_args()))
    print(result.version, result.channel, result.fingerprint)
    for artifact in result.artifacts:
        print(artifact.sha256, artifact.file)


if __name__ == "__main__":
    main()
