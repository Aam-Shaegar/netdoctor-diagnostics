import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from deploy.company.layout import check, create
from deploy.offline import install, manifest, references, verified
from deploy.preview.launch import architecture, engine
from release.server import pack
from tests import fleet


def command(folder, *args, data="", expected=True):
    process = subprocess.run(
        [sys.executable, "-I", folder / "manage.py", *args],
        input=data,
        text=True,
        check=False,
        capture_output=True,
        timeout=300,
    )
    if expected != (process.returncode == 0):
        print("Ошибка поставки", args[0], process.returncode)
        raise RuntimeError(process.stderr[-350:])
    return process.stdout


def initialize(folder: Path, base: Path, env: dict):
    shutil.copyfile(folder / "servers.json", base / "servers.json")
    source = base / "plan.json"
    initial = source.read_text()
    answers = "\n".join(
        (
            "staging",
            env["site"]["organization"],
            env["site"]["service"],
            env["site"]["alpha"],
            env["site"]["beta"],
            env["administrator"],
            env["database"]["host"],
            "",
            "",
            "",
            env["east"],
            env["west"],
            "",
        )
    )

    def admin(*args, expected=True):
        return command(folder, "admin", base, *args, data=answers, expected=expected)

    admin("wizard", "--out", "plan.json", expected=False)
    assert source.read_text() == initial
    admin("wizard", "--out", "local.json")
    local = base / "local.json"
    config = json.loads(local.read_text())
    assert config["format"] == "deployment.offline.v1"
    assert config["site"] == env["site"]
    config.update(uid=env["uid"], gid=env["gid"])
    source.write_text(json.dumps(config))
    data = manifest(folder / "servers.json")
    if data["format"] == "servers.v2":
        report = json.loads(admin("check-plan", "--plan", "plan.json"))
        assert (
            report["plan"] == "valid"
            and report["matched_bundle"]
            and report["environment"] == "staging"
        )
    admin("prepare", "--plan", "plan.json", "--certificates", "materials", "--out", "kit")
    assert json.loads(admin("check", "--root", "kit"))["layout"] == "valid"
    return {**references(data), "platform": "linux/" + data["architecture"]}


def emulated(folder: Path):
    data = verified(folder, include_images=True)
    platform = "linux/" + data["architecture"]
    assert data["architecture"] != architecture()
    command(folder, "status", expected=False)
    install(folder, data)
    names = references(data)
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--platform",
            platform,
            "--network=none",
            "--pull=never",
            "--read-only",
            names["operator"],
            "--help",
        ],
        check=True,
        timeout=60,
        stdout=subprocess.DEVNULL,
    )

    def prepare(base, env):
        shutil.copyfile(folder / "servers.json", base / "servers.json")
        source = base / "plan.json"
        config = {
            **env,
            "format": "deployment.offline.v1",
            **{role: names[role] for role in ("application", "point", "edge")},
        }
        source.write_text(json.dumps(config))
        create(source, base / "materials", base / "kit")
        check(base / "kit")
        return {**names, "platform": platform}

    print("Только тестовая эмуляция", platform, flush=True)
    fleet.run(prepare)


def run(folder: Path):
    data = verified(folder, include_images=True)
    assert data["architecture"] == architecture()
    if data["format"] == "servers.v2":
        from tests.planner import run as exercise_planner

        assert (folder / "plan.html").read_bytes() == Path(
            "dist/planner/NetDoctor.html"
        ).read_bytes()
        exercise_planner(folder / "servers.json")
    command(folder, "verify")
    result = command(folder, "load")
    assert "Сверены 4 образа" in result
    args = ["docker", "image", "load", "--quiet", "--input", folder / "images.tar.gz"]
    subprocess.run(args, check=True, timeout=420, stdout=subprocess.DEVNULL)
    command(folder, "status")
    command(folder, "load")
    print("Полный импорт и повторный запуск подтверждены", flush=True)
    fleet.run(lambda base, env: initialize(folder, base, env))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--kit", type=Path)
    parser.add_argument("--emulate", action="store_true")
    args = parser.parse_args()
    engine()
    if args.emulate:
        if not args.kit:
            parser.error("Нужен готовый комплект для проверки на другой архитектуре")
        emulated(args.kit.resolve())
        return
    if args.kit:
        run(args.kit.resolve())
        return
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work) / "servers"
        pack(folder, architecture(), planner=True)
        assert not any(file.stat().st_mode & 0o077 for file in folder.iterdir())
        run(folder)


if __name__ == "__main__":
    main()
