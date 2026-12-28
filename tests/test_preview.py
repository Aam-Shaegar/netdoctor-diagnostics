import json
import os
import secrets
import socket
from pathlib import Path

import pytest

from deploy.preview import launch, seed
from release import preview

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Локальный показ для macOS и Linux")


@pytest.fixture
def pack(tmp_path, monkeypatch):
    def package(source, folder, machine):
        (folder / "images.tar.gz").write_bytes(secrets.token_bytes(64))
        return {key: secrets.token_hex(32) for key in launch.TARGETS}

    monkeypatch.setattr(preview, "engine", lambda: None)
    monkeypatch.setattr(preview, "architecture", lambda: "amd64")
    monkeypatch.setattr(preview, "package_images", package)
    result = tmp_path / "Новый показ"
    preview.build(result)
    return result


def test_independent_bundle_no_accounts_or_replacement(pack):
    manifest = launch.verify(pack)
    assert manifest["architecture"] == "amd64"
    assert set(manifest["files"]) | {"preview.json"} == {f.name for f in pack.iterdir()}
    assert all(f.is_file() for f in pack.iterdir())
    assert b"ND_BOOK" in (pack / "desk.js").read_bytes()
    assert "staff.json" not in manifest["files"]
    assert all(f.stat().st_mode & 0o777 == 0o700 for f in pack.glob("*.command"))
    with pytest.raises(FileExistsError):
        preview.build(pack)
    image = pack / "images.tar.gz"
    image.write_bytes(secrets.token_bytes(64))
    with pytest.raises(launch.Stop, match="Контрольная сумма"):
        launch.verify(pack)
    launch.verify(pack, stopping=True)
    (pack / "compose.lab.yaml").write_text("services: {}")
    with pytest.raises(launch.Stop, match="Контрольная сумма"):
        launch.verify(pack, stopping=True)


def test_wrong_machine_or_collision_cannot_load_images(pack, monkeypatch):
    manifest = launch.verify(pack)
    monkeypatch.setattr(launch, "architecture", lambda: "arm64")
    monkeypatch.setattr(launch, "docker", lambda *args, **kwargs: pytest.fail("Запуск Docker"))
    with pytest.raises(launch.Stop, match="архитектуры"):
        launch.load_images(pack, manifest)
    monkeypatch.setattr(launch, "architecture", lambda: "amd64")
    monkeypatch.setattr(launch, "identity", lambda name: secrets.token_hex(32))
    with pytest.raises(launch.Stop, match="Перезапись"):
        launch.load_images(pack, manifest)
    for weird in ["../path", "unknown", "bad:tag", "--invalid"]:
        with pytest.raises(launch.Stop):
            launch.tag("arm64", weird, secrets.token_hex(32))


def test_load_refuses_wrong_content_after_import(pack, monkeypatch):
    manifest = launch.verify(pack)
    calls = []
    monkeypatch.setattr(launch, "architecture", lambda: "amd64")
    monkeypatch.setattr(launch, "docker", lambda *args, **kwargs: calls.append(args))
    monkeypatch.setattr(launch, "identity", lambda name: None)
    with pytest.raises(launch.Stop, match="состава"):
        launch.load_images(pack, manifest)
    assert calls == [("image", "load", "--input", str(pack / "images.tar.gz"))]


def test_restart_accepts_closed_connections_but_not_a_listener(monkeypatch):
    with socket.socket() as service:
        service.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        service.bind(("127.0.0.1", 0))
        service.listen(1)
        service.settimeout(3)
        address = service.getsockname()
        monkeypatch.setattr(launch, "PORTS", (address[1],))
        with pytest.raises(launch.Stop, match="занят"):
            launch.free_ports()
        with socket.create_connection(address, timeout=3) as client:
            connection, _ = service.accept()
            connection.close()
            assert client.recv(1) == b""
    launch.free_ports()


def test_scope_and_private_files(tmp_path, monkeypatch):
    folder = tmp_path / "Данные"
    key = launch.session(folder, True)
    assert launch.session(folder, False) == key
    monkeypatch.setenv("ND_SITE_FILE", "/outside")
    monkeypatch.setenv("COMPOSE_FILE", "/outside")
    env = launch.environment(folder)
    assert "ND_SITE_FILE" not in env and "COMPOSE_FILE" not in env
    assert env["COMPOSE_DISABLE_ENV_FILE"] == "1"
    output = folder / "data"
    launch.write(output, "example")
    alias = folder / "reference"
    alias.symlink_to(output)
    for attempt in (
        lambda: launch.private_file(alias),
        lambda: launch.write(alias, "new", replace=True),
    ):
        with pytest.raises(launch.Stop):
            attempt()
    assert launch.private_file(output) == b"example"
    output.chmod(0o644)
    with pytest.raises(launch.Stop, match="права"):
        launch.private_file(output)
    folder.chmod(0o755)
    with pytest.raises(launch.Stop, match="закрытый"):
        launch.session(folder, True)


def test_unrelated_state_and_invalid_identifier(tmp_path):
    root = tmp_path / "common"
    root.mkdir(mode=0o700)
    (root / "existing").touch()
    with pytest.raises(launch.Stop, match="нет проекта"):
        launch.session(root, True)
    launch.write(root / "project", "production")
    with pytest.raises(launch.Stop, match="идентификатор"):
        launch.session(root, False)
    assert (root / "existing").is_file()


def test_enrollment_cannot_target_another_company(tmp_path):
    root = tmp_path / "prefs"
    launch.session(root, True)
    folder = root / "lab" / "private"
    folder.mkdir(mode=0o700, parents=True)
    people = {"admin": {"organization": "outside"}}
    launch.write(folder / "staff.json", json.dumps(people))
    with pytest.raises(launch.Stop, match="учётную"):
        launch.desk(Path("deploy/preview"), root)
    assert not (root / "NetDoctor.html").exists()


@pytest.mark.parametrize(
    "env,flag", [("staging", "synthetic"), ("production", "synthetic"), ("development", "")]
)
def test_examples_are_for_explicit_demo_only(monkeypatch, env, flag):
    monkeypatch.setenv("ND_ENV", env)
    monkeypatch.setenv("ND_PREVIEW", flag)
    monkeypatch.setattr(seed, "setup", lambda: pytest.fail("Началась подготовка базы"))
    with pytest.raises(RuntimeError, match="отдельный"):
        seed.main()
