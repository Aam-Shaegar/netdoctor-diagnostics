import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from release.catalog import publish
from release.macos import image
from release.package import package, signing_key


def run(*args, limit=90):
    completed = subprocess.run(args, check=True, timeout=limit, stdout=subprocess.PIPE)
    return completed.stdout


def catalog(root, target, source, key):
    directory = root / "catalog"
    verified = publish(
        {target: source},
        directory,
        signing_key(key),
        "NetDoctor · локальный стенд",
        "test",
        "0.2.0",
    )
    entry = verified.artifacts[0]
    assert entry.target == target and entry.size == source.stat().st_size
    return directory / entry.file, entry.sha256


def macos(root, app, tools, key):
    target = "macos-aarch64" if platform.machine() == "arm64" else "macos-x86_64"
    output = root / "test.dmg"
    image(app, tools, output)
    verified, digest = catalog(root, target, output, key)
    mount = root / "mounted"
    mount.mkdir()
    run("hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", mount, verified)
    try:
        assert (mount / "Applications").readlink() == Path("/Applications")
        installed = root / "Applications test/NetDoctor.app"
        shutil.copytree(mount / "NetDoctor.app", installed)
        run("codesign", "--verify", "--strict", "--deep", installed)
        for name in ("netdoctor", "nd-model", "nd-update"):
            run("codesign", "--verify", "--strict", mount / "Tools" / name)
    finally:
        run("hdiutil", "detach", mount)
    for _ in range(2):
        data = json.loads(run(installed / "Contents/MacOS/netdoctor-desktop", "--self-check"))
        assert data["scenario"] == "ND-01" and data["sent"] == 0
        assert data["windows"][0]["alpha"]["missed"] == 19
        assert data["decision"]["cause"] == "wireless"
    shutil.rmtree(installed)
    assert not installed.exists()
    return {"target": target, "installer": "dmg", "sha256": digest, "offline_restarts": 1}


def reject_unconfigured_publisher(params, destination, work):
    notices = work / "notices.txt"
    notices.write_text("Test only", encoding="utf-8")
    isolated = {**os.environ, "ND_SIGNTOOL": "", "ND_WINDOWS_CERT": "", "ND_TIMESTAMP": ""}
    for options in ([], [f"/DSIGN_PYTHON={sys.executable}", f"/DNOTICES={notices}"]):
        refused = subprocess.run(
            [*params, "/DMODE=install", *options, "release/windows.nsi"],
            capture_output=True,
            check=False,
            env=isolated,
            timeout=60,
        )
        assert refused.returncode != 0 and not destination.exists()
        if not options:
            assert b"SIGN_PYTHON" in (refused.stdout + refused.stderr).replace(b"\x00", b"")


def windows(root, app, tools, key):
    if (
        os.getenv("GITHUB_ACTIONS") != "true"
        or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"
        or os.getenv("RUNNER_OS") != "Windows"
    ):
        raise RuntimeError("Установка разрешена только на одноразовой Windows в GitHub Actions")
    import winreg

    record = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\NetDoctor"

    def location():
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, record, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY
            ) as handle:
                return Path(winreg.QueryValueEx(handle, "InstallLocation")[0])
        except FileNotFoundError:
            return None

    local = Path(os.environ["LOCALAPPDATA"])
    installed = local / "Programs/NetDoctor"
    link = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/NetDoctor.lnk"
    profile = local / "app.netdoctor.diagnostics"
    if location() or any(p.exists() or p.is_symlink() for p in (installed, link, profile)):
        raise RuntimeError("Машина уже использовалась для установки")
    compiler = (
        shutil.which("makensis") or Path(os.environ["PROGRAMFILES(X86)"]) / "NSIS/makensis.exe"
    )
    target = "windows-x86_64"
    digests = []
    updater = installed / "nd-update.exe"
    store = installed / "versions"
    for revision in (1, 2):
        work = root / str(revision)
        candidate = work / "candidate"
        work.mkdir()
        package(app, candidate, key, revision, target, "test", 100, "0.2.0")
        destination = work / "NetDoctor.exe"
        params = [
            compiler,
            "/V2",
            "/INPUTCHARSET",
            "UTF8",
            f"/DOUTPUT={destination}",
            f"/DBUNDLE={candidate}",
            f"/DTOOLS={tools}",
            f"/DICON={Path('src-tauri/icons/icon.ico').resolve()}",
        ]
        if revision == 1:
            reject_unconfigured_publisher(params, destination, work)
        run(*params, "/DMODE=test", "release/windows.nsi")
        verified, digest = catalog(work, target, destination, key)
        digests.append(digest)
        run(verified, "/S")
        assert location() == installed and link.is_file()
        assert (installed / "nd-model.exe").is_file() and (installed / "Uninstall.exe").is_file()
        assert (store / f"release-{revision}/payload/netdoctor-desktop.exe").is_file()
        checked = run(updater, "check", store).decode().splitlines()[-1]
        assert checked.endswith(f" {revision}")
        assert not profile.exists()
    run(updater, "rollback", store)
    assert run(updater, "check", store).decode().splitlines()[-1].endswith(" 1")
    run(installed / "Uninstall.exe", "/S")
    for _ in range(120):
        if not installed.exists() and not link.exists() and location() is None:
            break
        time.sleep(0.25)
    else:
        raise RuntimeError("После удаления остались файлы или регистрация программы")
    assert not profile.exists()
    return {
        "target": target,
        "installer": "nsis",
        "sha256": digests,
        "rollback": True,
        "publisher_required": True,
    }


def exercise(app, tools, key):
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        if sys.platform == "darwin":
            result = macos(root, app, tools, key)
        elif sys.platform == "win32":
            result = windows(root, app, tools, key)
        else:
            raise RuntimeError("Неподдерживаемая ОС")
        return {**result, "channel": "test", "uninstalled": True, "publisher_approved": False}
