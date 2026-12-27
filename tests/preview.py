import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from deploy.preview import launch
from deploy.preview.launch import available, compose, private_file, request, session, verify
from release.preview import build


def run(bundle: Path, root: Path, action: str) -> None:
    cmd = [sys.executable, "-I", "-B", bundle / "launch.py", action, "--no-open", "--state", root]
    result = subprocess.run(cmd, capture_output=True, timeout=500, check=False)
    if result.returncode:
        raise RuntimeError(f"Ошибка {action} · {result.stderr.decode()[:300]}")
    if action == "start":
        for data in json.loads(private_file(root / "lab/private/staff.json")).values():
            assert not any(
                data[field].encode() in result.stdout + result.stderr
                for field in ("credential", "factor")
            )


def exercise(bundle: Path, root: Path) -> None:
    verify(bundle)
    try:
        run(bundle, root, "start")
        assert available(root)
        key = session(root, False)
        run(bundle, root, "status")
        initial = private_file(root / "lab/private/staff.json")
        assert b"ND_BOOK" not in private_file(root / "NetDoctor.html")
        identifier = json.loads(request(8710, "/install/company.json")[2])["installation"]
        result = subprocess.run(
            ["node", "tests/preview.mjs", root / "NetDoctor.html"], check=False, timeout=105
        )
        if result.returncode:
            raise RuntimeError("Не удался вход на демонстрационный стенд")
        run(bundle, root, "start")
        assert key == session(root, False) and available(root)
        run(bundle, root, "stop")
        assert not available(root) and not (root / "NetDoctor.html").exists()
        run(bundle, root, "start")
        assert available(root)
        current = json.loads(request(8710, "/install/company.json")[2])
        assert (
            identifier == current["installation"] and current["profile"]["name"] == "Локальная сеть"
        )
        assert initial == private_file(root / "lab/private/staff.json")
        run(bundle, root, "stop")
        assert not available(root)
        verify(bundle)
        print("Перезапуск сохранил организацию, оформление и ключи. Остановка убрала панель.")
    finally:
        if (root / "runtime.json").is_file():
            compose(bundle, root, session(root, False), "down", "--volumes", "--timeout", "15")


def confirm_export(bundle: Path) -> None:
    doc = verify(bundle)
    images = launch.load_images(bundle, doc)
    assert images == launch.load_images(bundle, doc, reload_verified=True)
    print("Повторная загрузка архива и состав образов подтверждены")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--kit", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as work:
        base = Path(work)
        bundle = args.kit or base / "Показ"
        if not args.kit:
            build(bundle)
            confirm_export(bundle)
        exercise(bundle.resolve(), base / "Данные стенда")


if __name__ == "__main__":
    main()
