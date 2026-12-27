import argparse
import gzip
import json
import re
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

from deploy.preview.launch import TARGETS, architecture, digest, engine, identity, tag


def postgres(source: Path) -> str:
    compose = (source / "deploy/compose.lab.yaml").read_text()
    refs = re.findall(
        r"^\s*image: (postgres:[a-z0-9.-]+@sha256:[a-f0-9]{64})$", compose, re.MULTILINE
    )
    if len(refs) != 1:
        raise ValueError("Нужен один образ PostgreSQL с проверяемым идентификатором")
    ref = refs[0]
    if not identity(ref):
        subprocess.run(["docker", "image", "pull", "--quiet", ref], check=True)
    return ref


def package_images(source: Path, root: Path, machine: str) -> dict[str, str]:
    images = {}
    aliases = []
    for target in TARGETS:
        if target == "postgres":
            built = postgres(source)
        else:
            built = "netdoctor-preview-stage:" + secrets.token_hex(16)
            subprocess.check_output(
                [
                    "docker",
                    "build",
                    "--provenance=false",
                    "--quiet",
                    "--tag",
                    built,
                    "--target",
                    target,
                    "-f",
                    "deploy/Dockerfile",
                    ".",
                ],
                cwd=source,
                text=True,
            )
        signature = identity(built)
        if not signature:
            raise ValueError("Нет подтверждения состава образа")
        alias = tag(machine, target, signature)
        existing = identity(alias)
        if existing and existing != signature:
            raise ValueError("Имя занято другим образом")
        if not existing:
            subprocess.run(["docker", "image", "tag", built, alias], check=True)
        if identity(alias) != signature:
            raise ValueError("Проверка локального образа не прошла")
        if target != "postgres":
            subprocess.run(["docker", "image", "rm", built], check=True, stdout=subprocess.DEVNULL)
        images[target] = signature
        aliases.append(alias)
        print(f"Проверен образ {target}", flush=True)
    with subprocess.Popen(["docker", "image", "save", *aliases], stdout=subprocess.PIPE) as export:
        if export.stdout is None:
            raise RuntimeError("Упаковка не запущена")
        with gzip.GzipFile(root / "images.tar.gz", "wb", compresslevel=5, mtime=0) as writer:
            shutil.copyfileobj(export.stdout, writer, 1024 * 1024)
        if export.wait() != 0:
            raise RuntimeError("Проверка экспорта Docker завершилась ошибкой")
    return images


def build(dest: Path) -> None:
    if dest.exists() or dest.is_symlink():
        raise FileExistsError
    source = Path(__file__).resolve().parents[1]
    engine()
    machine = architecture()
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        folder = Path(tmp) / "NetDoctor"
        folder.mkdir(mode=0o700)
        files = source / "deploy/preview"
        for name in ("launch.py", "desk.html", "desk.css", "desk.js"):
            shutil.copyfile(files / name, folder / name)
        shutil.copyfile(source / "deploy/compose.lab.yaml", folder / "compose.lab.yaml")
        for label, action in (
            ("01 Запустить", "start"),
            ("02 Остановить", "stop"),
            ("03 Проверить", "status"),
        ):
            script = folder / (label + ".command")
            script.write_text(
                '#!/bin/sh\nset -eu\numask 077\ncd -P -- "$(dirname -- "$0")"\n'
                'PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.docker/bin:$PATH"\nexport PATH\n'
                "exec python3 -I -B ./launch.py " + action + "\n",
                encoding="utf-8",
            )
            script.chmod(0o700)
        shutil.copyfile(source / "docs/operations/preview.md", folder / "README.md")
        images = package_images(source, folder, machine)
        manifest = {
            "format": "preview.v1",
            "architecture": machine,
            "images": images,
            "files": {path.name: digest(path) for path in sorted(folder.iterdir())},
        }
        (folder / "preview.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        dest.mkdir(mode=0o700)
        folder.replace(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Собрать изолированную демонстрацию NetDoctor")
    parser.add_argument("--out", type=Path, required=True)
    build(parser.parse_args().out)
