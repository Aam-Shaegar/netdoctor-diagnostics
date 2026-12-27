import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

from release.paths import inspect


def image(app: Path, tools: Path, destination: Path, notices: Path | None = None) -> None:
    if (
        destination.exists()
        or destination.suffix != ".dmg"
        or app.is_symlink()
        or any(p.is_symlink() for p in app.rglob("*"))
    ):
        raise ValueError("Нужен новый образ и проверенное приложение")
    destination.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        folder = Path(temp) / "root"
        folder.mkdir()
        target = folder / "NetDoctor.app"
        shutil.copytree(app, target)
        subprocess.run(["codesign", "--verify", "--strict", "--deep", target], check=True)
        utilities = folder / "Tools"
        utilities.mkdir()
        for name in ("nd-update", "nd-model", "netdoctor"):
            shutil.copy2(tools / name, utilities / name)
            subprocess.run(["codesign", "--verify", "--strict", utilities / name], check=True)
        if notices:
            shutil.copy2(notices, folder / "ThirdPartyNotices.txt")
        for entry in folder.rglob("*"):
            if entry.is_file():
                inspect(entry)
        (folder / "Applications").symlink_to("/Applications", target_is_directory=True)
        temporary = Path(temp) / "NetDoctor.dmg"
        subprocess.run(
            [
                "hdiutil",
                "create",
                "-fs",
                "HFS+",
                "-volname",
                "NetDoctor",
                "-srcfolder",
                folder,
                "-format",
                "UDZO",
                temporary,
            ],
            check=True,
        )
        subprocess.run(["hdiutil", "verify", temporary], check=True)
        temporary.rename(destination)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--tools", type=Path, required=True)
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument("--notices", type=Path)
    args = parser.parse_args()
    image(args.app, args.tools, args.dest, args.notices)


if __name__ == "__main__":
    main()
