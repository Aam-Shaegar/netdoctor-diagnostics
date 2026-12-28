import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Publisher:
    tool: Path
    shell: Path
    certificate: str

    @classmethod
    def load(cls) -> "Publisher":
        if sys.platform != "win32":
            raise ValueError("Для подписи и проверки нужен выделенный узел Windows")
        tool = Path(os.getenv("ND_SIGNTOOL", ""))
        shell = Path(os.getenv("SYSTEMROOT", "")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        for path in (tool, shell):
            if not path.is_absolute() or path.is_symlink() or not path.is_file():
                raise ValueError("Проверьте ND_SIGNTOOL и каталог Windows PowerShell")
        if tool.name.lower() != "signtool.exe":
            raise ValueError("В ND_SIGNTOOL ожидается путь к signtool.exe")
        certificate = os.getenv("ND_WINDOWS_CERT", "").strip().upper()
        if not re.fullmatch("[0-9A-F]{40}", certificate):
            raise ValueError("В ND_WINDOWS_CERT ожидается отпечаток сертификата издателя")
        return cls(tool, shell, certificate)

    def verify(self, file: Path) -> None:
        file = executable(file)
        subprocess.run(
            [self.tool, "verify", "/pa", "/all", "/tw", file],
            check=True,
            timeout=120,
        )
        subprocess.run(
            [
                self.shell,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                (
                    "$ErrorActionPreference='Stop';"
                    "$sig=Get-AuthenticodeSignature -LiteralPath $env:ND_PACKAGE;"
                    "if ($sig.Status -ne 'Valid' -or "
                    "$sig.SignerCertificate.Thumbprint -ne $env:ND_WINDOWS_CERT) {exit 1}"
                ),
            ],
            check=True,
            timeout=120,
            env={**os.environ, "ND_PACKAGE": str(file), "ND_WINDOWS_CERT": self.certificate},
        )

    def sign(self, file: Path) -> None:
        file = executable(file)
        timestamp = os.getenv("ND_TIMESTAMP", "")
        address = urlsplit(timestamp)
        if (
            not re.fullmatch(
                r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?(?:/[a-zA-Z0-9._~/-]*)?", timestamp
            )
            or not address.hostname
            or not address.hostname.strip(".-")
            or address.port == 0
        ):
            raise ValueError(
                "Укажите в ND_TIMESTAMP публичный адрес HTTPS службы времени без параметров"
            )
        with tempfile.TemporaryDirectory(dir=file.parent) as temp:
            candidate = Path(temp) / "candidate.exe"
            shutil.copyfile(file, candidate)
            subprocess.run(
                [
                    self.tool,
                    "sign",
                    "/s",
                    "My",
                    "/sha1",
                    self.certificate,
                    "/fd",
                    "SHA256",
                    "/tr",
                    timestamp,
                    "/td",
                    "SHA256",
                    candidate,
                ],
                check=True,
                timeout=120,
            )
            self.verify(candidate)
            candidate.replace(file)


def executable(path: Path) -> Path:
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("Для выпуска нужен отдельный обычный файл")
    with path.open("rb") as stream:
        header = stream.read(64)
        if header[:2] == b"MZ" and len(header) == 64:
            stream.seek(int.from_bytes(header[60:64], "little"))
            if stream.read(6) in {b"PE\0\0\x4c\x01", b"PE\0\0\x64\x86"}:
                return path.resolve(strict=True)
    raise ValueError("Ожидается исполняемый файл Windows x86 или x64")


def main() -> None:
    parser = argparse.ArgumentParser(description="Сборочная площадка Windows · подпись и проверка")
    parser.add_argument("action", choices=("sign", "verify"))
    parser.add_argument("file", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        publisher = Publisher.load()
        sources = [executable(p) for p in args.file]
        if len(set(sources)) != len(sources):
            raise ValueError("Файлы для подписи не должны повторяться")
        for source in sources:
            if args.action == "sign":
                publisher.sign(source)
            else:
                publisher.verify(source)
    except ValueError as exc:
        parser.error(str(exc))
    except (OSError, subprocess.SubprocessError):
        parser.error("Выпуск остановлен. Проверьте SDK, файл, издателя и службу времени")


if __name__ == "__main__":
    main()
