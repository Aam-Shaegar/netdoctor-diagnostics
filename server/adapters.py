import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any

import pyotp
from cryptography.fernet import Fernet


class Vault:
    def __init__(self, key: bytes):
        self.cipher = Fernet(key)
        self.index_key = hmac.digest(key, b"netdoctor/v1/lookup", "sha256")

    def digest(self, scope: str, value: str) -> bytes:
        return hmac.digest(self.index_key, (scope + "\0" + value).encode(), "sha256")

    def seal(self, value: dict[str, Any]) -> bytes:
        return self.cipher.encrypt(
            json.dumps(value, separators=(",", ":"), allow_nan=False).encode()
        )

    def open(self, content: bytes) -> dict[str, Any]:
        return json.loads(self.cipher.decrypt(content))

    def verify_factor(self, sealed: bytes, otp: str, now: datetime) -> int | None:
        factor = pyotp.TOTP(self.open(sealed)["factor"])
        if not factor.verify(otp, for_time=now):
            return None
        return factor.timecode(now)

    def create_staff(self, login: str) -> tuple[dict[str, str], bytes, bytes]:
        access = secrets.token_urlsafe(32)
        factor = pyotp.random_base32()
        return (
            {"login": login, "credential": access, "factor": factor},
            self.digest("credential", access),
            self.seal({"factor": factor}),
        )


def secret(path: Path) -> bytes:
    if path.is_symlink() or (path.stat().st_mode & 0o077 and os.name != "nt"):
        raise ValueError("Файл ключа должен быть доступен только владельцу")
    return path.read_bytes().strip()


def fingerprint(value: dict[str, Any]) -> bytes:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).digest()
