import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from common.files import private


def main() -> None:
    target = Path(os.environ.get("CARGO_TARGET_DIR", "target")) / "debug"
    installer = target / ("nd-model.exe" if sys.platform == "win32" else "nd-model")
    with tempfile.TemporaryDirectory() as root:
        base = Path(root)
        key = base / "key"
        private(key, Ed25519PrivateKey.generate().private_bytes_raw())
        today = datetime.now(UTC).date()
        versions = []
        for label, days in [("first", 30), ("next", 60), ("expired", -1)]:
            source = base / label
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "ml.train",
                    "--dest",
                    source,
                    "--key-file",
                    key,
                    "--expires",
                    (today + timedelta(days=days)).isoformat(),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            versions.append(json.loads((source / "manifest.json").read_bytes())["version"])
        first = base / "first"
        public = first / "public.hex"
        store = base / "installed"
        for name in ("basic.onnx", "radio.onnx"):
            assert (first / name).read_bytes() == (base / "next" / name).read_bytes()
        for label, expected in zip(("first", "next"), versions[:2], strict=True):
            result = subprocess.check_output([installer, "install", store, public, base / label])
            assert result.decode().strip() == expected
        shutil.copytree(first, base / "damaged")
        (base / "damaged" / "radio.onnx").write_bytes(b"invalid")
        shutil.copytree(first, base / "unsigned")
        (base / "unsigned" / "manifest.sig").write_bytes(b"0" * 64)
        for label, reason in [
            ("expired", "Expired"),
            ("damaged", "Incompatible"),
            ("unsigned", "Incompatible"),
        ]:
            result = subprocess.run(
                [installer, "install", store, public, base / label],
                check=False,
                capture_output=True,
            )
            assert result.returncode and reason in result.stderr.decode()
            assert json.loads((store / "selection.json").read_bytes())["current"] == versions[1]
        (store / "interrupted").mkdir()
        previous = subprocess.check_output([installer, "rollback", store, public])
        assert previous.decode().strip() == versions[0]
        for flag, command in [("recommendations.off", "recommendations"), ("disabled", "model")]:
            for verb, exists in [("disable", True), ("enable", False)]:
                subprocess.run([installer, f"{verb}-{command}", store], check=True)
                assert (store / flag).is_file() is exists
        subprocess.run([installer, "revoke", store, versions[0]], check=True)
        assert (
            subprocess.check_output([installer, "status", store, public]).decode().strip()
            == versions[1]
        )
        subprocess.run([installer, "revoke", store, versions[1]], check=True)
        assert subprocess.run(
            [installer, "status", store, public], check=False, capture_output=True
        ).returncode
        print("Signed install, expiry, corruption, rollback, switches, revocation and fallback OK")


if __name__ == "__main__":
    main()
