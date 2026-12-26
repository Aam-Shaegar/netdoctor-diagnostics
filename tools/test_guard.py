import io
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from guard import LIMIT, scan_zip, validate


class PublicationGuard(unittest.TestCase):
    def test_allowed(self):
        validate("tests/e8.json", b'{"sent":180,"missed":18}')

    def test_private(self):
        for name, data in [
            (".env.lab", b""),
            ("raw.weights.onnx", b""),
            ("example.txt", b"ghp_" + b"x" * 24),
            ("example.md", b"192" + b".168" + b".3.1"),
            ("example.md", b"\x00"),
            ("file.md", b"/Users/" + b"example/work"),
            ("normal.md", b"a" * (LIMIT + 1)),
        ]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate(name, data)

    def test_archive(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("../out", b"a")
        with self.assertRaises(ValueError):
            scan_zip(buf.getvalue())

    def test_forced_add(self):
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(["git", "init", "-q", root], check=True)
            Path(root, ".env").write_text("sample")
            subprocess.run(["git", "add", "-f", ".env"], cwd=root, check=True)
            result = subprocess.run(
                [sys.executable, Path(__file__).with_name("guard.py")],
                cwd=root,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("запрещённое имя", result.stderr.decode())
