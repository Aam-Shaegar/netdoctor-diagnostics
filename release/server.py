import argparse
import json
import re
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

from deploy.offline import (
    ARCHES,
    FILES,
    PLANNER_FILES,
    TARGETS,
    Invalid,
    checksum,
    inspect_image,
    tag,
    verified,
)
from deploy.preview.launch import Stop, architecture, engine
from release.images import save_images


def gateway(root: Path) -> str:
    pins = []
    for role in ("service", "point"):
        document = (root / f"deploy/compose.{role}.yaml").read_text()
        (ref,) = re.findall(
            r"^\s*image: (caddy:[a-z0-9.-]+@sha256:[a-f0-9]{64})$", document, re.MULTILINE
        )
        pins.append(ref)
    if pins[0] != pins[1]:
        raise Invalid("На площадках должны использоваться одинаковые сборки Caddy.")
    return pins[0]


def build_one(root: Path, target: str, machine: str) -> str:
    temporary = "netdoctor-build:" + secrets.token_hex(18)
    image = [
        "docker",
        "build",
        "--platform",
        "linux/" + machine,
        "--provenance=false",
        "--quiet",
        "--tag",
        temporary,
    ]
    content = None
    if target == "edge":
        image.append("-")
        content = "FROM " + gateway(root) + "\n"
    else:
        image.extend(("--target", target, "-f", "deploy/Dockerfile", "."))
    subprocess.run(
        image,
        input=content,
        check=True,
        text=True,
        cwd=root,
        stdout=subprocess.DEVNULL,
        timeout=1200,
    )
    try:
        fingerprint = inspect_image(temporary, machine)
        if not fingerprint:
            raise Invalid("Убедитесь, что Docker загрузил собранный образ.")
        alias = tag(machine, target, fingerprint)
        present = inspect_image(alias, machine)
        if present is None:
            subprocess.run(["docker", "image", "tag", temporary, alias], check=True)
        if inspect_image(alias, machine) != fingerprint:
            raise Invalid("Локальная метка уже занята другой сборкой.")
        return fingerprint
    finally:
        subprocess.run(["docker", "image", "rm", temporary], check=True, stdout=subprocess.DEVNULL)


def pack(output: Path, machine: str, *, planner: bool = False) -> None:
    if output.exists() or output.is_symlink() or machine not in ARCHES:
        raise Invalid("Нужны новый путь и архитектура amd64 или arm64.")
    source = Path(__file__).resolve().parents[1]
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        folder = Path(tmp) / "servers"
        folder.mkdir(mode=0o700)
        shutil.copyfile(source / "deploy/offline.py", folder / "manage.py")
        shutil.copyfile(source / "docs/operations/offline.md", folder / "README.md")
        if planner:
            page = source / "dist/planner/NetDoctor.html"
            if page.is_symlink() or not page.is_file() or not 1 <= page.stat().st_size <= 1_048_576:
                raise Invalid(
                    "Сначала соберите планировщик из исходников через npm ci и npm run build."
                )
            shutil.copyfile(page, folder / "plan.html")
        images = {}
        names = []
        for target in TARGETS:
            print("Собираю", target, "linux/" + machine, flush=True)
            result = build_one(source, target, machine)
            images[target] = result
            names.append(tag(machine, target, result))
        save_images(names, folder / "images.tar.gz")
        data = {
            "format": "servers.v2" if planner else "servers.v1",
            "architecture": machine,
            "images": images,
            "files": {
                name: checksum(folder / name) for name in (PLANNER_FILES if planner else FILES)
            },
        }
        index = folder / "servers.json"
        index.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        verified(folder, include_images=True)
        for file in folder.iterdir():
            file.chmod(0o600)
        print("SHA256 servers.json", checksum(index))
        output.mkdir(mode=0o700)
        folder.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Собрать серверные образы NetDoctor без данных компании"
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--arch", choices=ARCHES)
    parser.add_argument(
        "--planner", action="store_true", help="Вложить автономный планировщик из dist/planner"
    )
    args = parser.parse_args()
    try:
        engine()
        pack(args.out, args.arch or architecture(), planner=args.planner)
    except (Invalid, Stop) as failure:
        raise SystemExit(str(failure)) from None
    except (OSError, ValueError, subprocess.SubprocessError):
        raise SystemExit(
            "Сборка не завершена. Проверьте платформу Docker, доступ к зависимостям и новое место назначения."
        ) from None
