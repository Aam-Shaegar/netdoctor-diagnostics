import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

SUFFIXES = {"macos-aarch64": "dmg", "macos-x86_64": "dmg", "windows-x86_64": "exe"}
MAX_INSTALLER = 96 * 1024 * 1024


def name(target: str, version: str) -> str:
    if target not in SUFFIXES or not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", version):
        raise ValueError("Неподдерживаемая платформа или версия")
    return f"NetDoctor-{version}-{target}.{SUFFIXES[target]}"


def read(path: Path, limit: int) -> bytes:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError("Ожидается обычный файл в пределах лимита")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise ValueError("Недопустимый размер загрузки")
    return data


@dataclass(frozen=True)
class Artifact:
    target: str
    file: str
    size: int
    sha256: str

    @classmethod
    def describe(cls, target: str, version: str, content: bytes) -> "Artifact":
        return cls(target, name(target, version), len(content), hashlib.sha256(content).hexdigest())


@dataclass(frozen=True)
class Publication:
    version: str
    channel: str
    publisher: str
    artifacts: tuple[Artifact, ...]
    contents: dict[str, bytes]
    fingerprint: str

    @classmethod
    def open(cls, root: Path, public: str, *, allow_test: bool = False) -> "Publication":
        key = bytes.fromhex(public)
        verifier = Ed25519PublicKey.from_public_bytes(key)
        raw = read(root / "catalog.json", 16_384)
        signature = read(root / "catalog.sig", 64)
        verifier.verify(signature, raw)
        spec = json.loads(raw)
        version = spec["version"]
        channel = spec["channel"]
        publisher = spec["publisher"]
        if (
            spec["schema"] != "installer.v1"
            or channel not in {"stable", "test"}
            or (channel == "test" and not allow_test)
            or not 1 <= len(spec["artifacts"]) <= len(SUFFIXES)
            or not isinstance(publisher, str)
            or not 1 <= len(publisher.strip()) <= 100
        ):
            raise ValueError("Каталог не разрешён для этого канала")
        contents = {"catalog.json": raw, "catalog.sig": signature}
        artifacts = []
        for item in spec["artifacts"]:
            target = item["target"]
            filename = name(target, version)
            payload = read(root / filename, MAX_INSTALLER)
            actual = Artifact.describe(target, version, payload)
            if actual != Artifact(**item) or filename in contents:
                raise ValueError("Размер, имя или контрольная сумма не совпадают")
            contents[filename] = payload
            artifacts.append(actual)
        return cls(
            version, channel, publisher, tuple(artifacts), contents, hashlib.sha256(key).hexdigest()
        )
