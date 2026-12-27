import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from release.package import initialize
from tests.decisions import scenario
from tests.updates import run


def main() -> None:
    if sys.platform not in {"darwin", "win32"}:
        raise RuntimeError("Нужна macOS или Windows")
    target = Path(os.environ.get("CARGO_TARGET_DIR", "target")).resolve() / "release"
    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError("Не найден npm")
    with tempfile.TemporaryDirectory() as work:
        directory = Path(work)
        key = directory / "publisher.key"
        initialize(key)
        model = directory / "model"
        subprocess.run([sys.executable, "-m", "ml.train", "--dest", model], check=True)
        env = {
            **os.environ,
            "ND_RELEASE_PUBLIC_KEY": key.with_suffix(".hex").read_text(),
            "ND_MODEL_PUBLIC_KEY": (model / "public.hex").read_text(),
            "ND_MODEL_BUNDLE": str(model),
        }
        subprocess.run(
            ["cargo", "build", "--locked", "--release", "--bins", "--example", "evaluate"],
            check=True,
            env=env,
        )
        options = [npm, "run", "tauri", "--", "build"]
        if sys.platform == "win32":
            options += ["--no-bundle"]
            application = target / "netdoctor-desktop.exe"
            tool = target / "nd-update.exe"
            example = target / "examples/evaluate.exe"
        else:
            options += ["--bundles", "app"]
            application = target / "bundle/macos/NetDoctor.app"
            tool = target / "nd-update"
            example = target / "examples/evaluate"
        subprocess.run(options, check=True, env=env)
        if sys.platform == "darwin":
            subprocess.run(
                ["codesign", "--force", "--deep", "--sign", "-", "--timestamp=none", application],
                check=True,
            )
        run(application, tool, key)
        print(scenario(target, model))
        subprocess.run(
            [
                sys.executable,
                "-m",
                "ml.verify",
                "--bundle",
                model,
                "--public",
                model / "public.hex",
                "--binary",
                example,
            ],
            check=True,
            env=env,
        )


if __name__ == "__main__":
    main()
