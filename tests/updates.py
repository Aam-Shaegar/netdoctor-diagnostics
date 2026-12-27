import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

from release.package import package


def run(source: Path, tool: Path, key: Path) -> None:
    target = "windows-x86_64"
    if platform.system() == "Darwin":
        target = "macos-aarch64" if platform.machine() == "arm64" else "macos-x86_64"
    with tempfile.TemporaryDirectory() as work:
        base = Path(work)
        store = base / "installed"
        events = []

        def execute(action, *args, ok=True):
            result = subprocess.run(
                [tool, action, store, *args], check=False, capture_output=True, timeout=60
            )
            assert (result.returncode == 0) == ok, (action, result.stderr.decode())
            events.append({"command": action, "accepted": ok})
            return result.stdout.decode().splitlines()

        for revision in range(1, 4):
            candidate = base / str(revision)
            package(source, candidate, key, revision, target, "test", 100, "0.2.0")
            execute("verify", candidate)
        execute("install", base / "1", ok=False)
        execute("test", base / "1")
        execute("test", base / "1")
        current = store / "active.json"
        initial = current.read_bytes()
        damaged = base / "bad"
        shutil.copytree(base / "2", damaged)
        for file in (damaged / "payload").rglob("*"):
            if file.is_file() and file.name.startswith("netdoctor-desktop"):
                with file.open("r+b") as out:
                    out.truncate(2048)
        execute("test", damaged, ok=False)
        assert current.read_bytes() == initial
        partial = store / "interrupted"
        partial.mkdir()
        (partial / "manifest.json").write_bytes(b"{")
        execute("test", partial, ok=False)
        assert current.read_bytes() == initial

        def check(revision):
            result = execute("check")
            assert result[-1].endswith(f" {revision}")
            if target.startswith("macos-"):
                receipt = json.loads(result[0])
                assert receipt["sent"] == 0 and receipt["decision"]["cause"] == "wireless"
                subprocess.run(
                    [
                        "codesign",
                        "--verify",
                        "--strict",
                        "--deep",
                        store / f"release-{revision}" / "payload/NetDoctor.app",
                    ],
                    check=True,
                )
            return result

        check(1)
        execute("test", base / "2")
        check(2)
        execute("rollback")
        check(1)
        execute("test", base / "2", ok=False)
        execute("test", base / "3")
        check(3)
        execute("revoke", "3")
        check(1)
        execute("revoke", "1")
        execute("check", ok=False)
        execute("remove", "keep-history")
        assert not current.exists() and not list(store.glob("release-*"))
        execute("status", ok=False)
        print(
            json.dumps(
                {
                    "target": target,
                    "package_source": "one_binary_three_signed_revisions",
                    "launcher_sha256": hashlib.sha256(tool.read_bytes()).hexdigest(),
                    "events": events,
                },
                indent=2,
            )
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--tool", type=Path, required=True)
    parser.add_argument("--key", type=Path, required=True)
    args = parser.parse_args()
    run(args.source, args.tool, args.key)


if __name__ == "__main__":
    main()
