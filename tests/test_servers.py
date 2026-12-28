import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from deploy import offline
from deploy.company.layout import check, create
from deploy.company.plan import NODES, Deployment
from release.server import pack
from tests.deployment_fixture import fixture, plan


def digest(value):
    return sha256(value.encode()).hexdigest()


def package(folder):
    folder.mkdir()
    for name in offline.FILES:
        (folder / name).write_text(name)
    data = {
        "format": "servers.v1",
        "architecture": "arm64",
        "files": {name: digest(name) for name in offline.FILES},
        "images": {target: digest(target) for target in offline.TARGETS},
    }
    source = folder / "servers.json"
    source.write_text(json.dumps(data))
    return source, data


def local(data):
    names = offline.references(data)
    return {
        **plan(),
        "format": "deployment.offline.v1",
        **{key: names[key] for key in ("application", "point", "edge")},
    }


def test_validate_all_files_and_block_replacement(tmp_path):
    source, data = package(tmp_path / "servers")
    folder = source.parent
    assert offline.verified(folder, include_images=True) == data
    target = folder / "images.tar.gz"
    target.write_bytes(b"damage")
    with pytest.raises(offline.Invalid):
        offline.verified(folder, include_images=True)
    target = folder / "manage.py"
    target.rename(folder / "original")
    target.symlink_to(folder / "original")
    with pytest.raises(offline.Invalid):
        offline.verified(folder, include_images=False)
    with pytest.raises(offline.Invalid):
        pack(folder, "arm64")
    for item in (
        {"format": "servers.v2"},
        {"architecture": "mips"},
        {"unexpected": 1},
        {"images": {}},
        {"files": {"../other": "test"}},
        {"images": dict.fromkeys(offline.TARGETS, digest("duplicate"))},
    ):
        source.write_text(json.dumps({**data, **item}))
        with pytest.raises(offline.Invalid):
            offline.manifest(source)


def test_wrong_product_architecture_or_mixed_sources(tmp_path):
    source, data = package(tmp_path / "servers")
    env = local(data)
    valid = Deployment.model_validate(env)
    valid.verify_bundle(source)
    mismatched = offline.tag("amd64", "edge", digest("edge"))
    for update in (
        {"application": plan()["application"]},
        {"format": "deployment.v1"},
        {"edge": None},
        {"edge": mismatched},
        {"application": env["point"]},
        {"edge": offline.tag("arm64", "edge", digest("point"))},
        {"point": "netdoctor-enterprise:latest"},
    ):
        with pytest.raises(ValidationError):
            Deployment.model_validate({**env, **update})
    data["images"]["application"] = digest("different")
    source.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        valid.verify_bundle(source)
    with pytest.raises(ValidationError):
        Deployment.model_validate({**plan(), "edge": env["edge"]})


def test_change_from_registry_to_bundle_retains_secrets(tmp_path):
    config, materials, prior = fixture(tmp_path)
    create(config, materials, prior)
    _, data = package(tmp_path / "servers")
    env = local(data)
    config.write_text(json.dumps(env))
    current = tmp_path / "current"
    create(config, materials, current, previous=prior)
    assert min(check(current).values()) > 0
    assert (prior / "cabinet/secrets/vault").read_bytes() == (
        current / "cabinet/secrets/vault"
    ).read_bytes()
    for node in NODES:
        path = current / node / "compose.yaml"
        text = path.read_text()
        assert "pull_policy: never" in text
        assert "@sha256" not in text
        assert env["application" if node == "cabinet" else "point"] in text
    path.write_text(text.replace("pull_policy: never", "pull_policy: always"))
    with pytest.raises(ValueError):
        check(current)


def test_no_overwrite_on_collision_or_incomplete_import(tmp_path, monkeypatch):
    folder = tmp_path / "servers"
    _, data = package(folder)
    calls = []

    def record(*args, **kwargs):
        calls.append(args[0])

    monkeypatch.setattr(offline.subprocess, "run", record)
    monkeypatch.setattr(offline, "inspect_image", lambda *_: digest("different"))
    with pytest.raises(offline.Invalid):
        offline.install(folder, data)
    assert not calls
    monkeypatch.setattr(offline, "inspect_image", lambda *_: None)
    with pytest.raises(offline.Invalid):
        offline.install(folder, data)
    assert len(calls) == 1 and calls[0][:3] == ["docker", "image", "load"]
    monkeypatch.setattr(offline, "inspect_image", lambda name, _: name[-64:])
    offline.install(folder, data)
    assert len(calls) == 1


def test_workdir_and_operation_are_explicit(tmp_path, monkeypatch):
    hashed = digest("fixture")
    assert offline.parameters(
        ["restore-privacy", "--privacy-file", "recovery/rights.ndp", "--sha256", hashed]
    ) == ["restore-privacy", "--privacy-file", "/workspace/recovery/rights.ndp", "--sha256", hashed]
    assert offline.parameters(["export-privacy", "--out", "snapshot"]) == [
        "export-privacy",
        "--out",
        "/workspace/snapshot",
    ]
    for arguments in (
        [],
        ["run"],
        ["wizard", "--out", "/outside"],
        ["prepare", "--out", "foo/../../other"],
        ["check", "--root"],
        ["wizard", "--bundle", "custom"],
        ["online", "--env", "test"],
        ["restore-privacy", "--sha256", "abc"],
        ["restore-privacy", "--privacy-file", "../wrong"],
        ["export-privacy", "--out", "/outside"],
    ):
        with pytest.raises(offline.Invalid):
            offline.parameters(arguments)
    folder = tmp_path / "servers"
    _, data = package(folder)
    home = tmp_path / "owner"
    home.mkdir(mode=0o700)
    calls = []

    def record(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(offline.subprocess, "run", record)
    monkeypatch.setattr(offline, "inspect_image", lambda name, _: name[-64:])
    for denied in (tmp_path, folder, tmp_path / "unknown"):
        with pytest.raises(offline.Invalid):
            offline.admin(folder, data, denied, ["wizard", "--out", "plan.json"])
    assert not calls
    for action in (*offline.LOCAL, *offline.REMOTE):
        offline.admin(folder, data, home, [action, "--help"])
        command = calls[-1]
        assert "--pull=never" in command and "--read-only" in command
        assert command[command.index("--network") + 1] == (
            "none" if action in offline.LOCAL else "bridge"
        )
        assert ("--bundle" in command) == (
            action in ("wizard", "prepare", "check-plan", "verify-site")
        )
        assert all("docker.sock" not in word for word in command)
    assert offline.parameters(["test-db", "--root", "kit"]) == [
        "test-db",
        "--root",
        str(Path("/workspace") / "kit"),
    ]


def test_owner_actions_have_no_implicit_write_or_unscoped_paths():
    from uuid import uuid4

    from deploy.company.operations import OPERATIONS

    assert set(OPERATIONS).issubset(offline.REMOTE)
    org = str(uuid4())
    args = ["retire", "--confirm-installation", org, "--casebook", "private/copy.jsonl"]
    assert offline.parameters(args) == [*args[:-1], "/workspace/private/copy.jsonl"]
    assert offline.parameters([*args, "--apply"])[-1] == "--apply"
    for denied in (
        ["retire", "--confirm-installation", "north"],
        ["renew-staff", "--login", "bad value"],
        ["retire", "--casebook", "../../book"],
    ):
        with pytest.raises(offline.Invalid):
            offline.parameters(denied)


def test_docker_config_and_filesystem_identity(monkeypatch):
    image = {
        "Os": "linux",
        "Architecture": "arm64",
        "RootFS": {"Layers": ["A", "B"]},
        "Config": {"Cmd": ["job"]},
    }

    def inspect(*args, **kwargs):
        return SimpleNamespace(returncode=0, stdout=json.dumps([image]).encode())

    monkeypatch.setattr(offline.subprocess, "run", inspect)
    original = offline.inspect_image("fake", "arm64")
    with pytest.raises(offline.Invalid):
        offline.inspect_image("fake", "amd64")
    image["Config"]["Cmd"].append("different")
    assert original != offline.inspect_image("fake", "arm64")
    image["Config"]["Cmd"].pop()
    image["RootFS"]["Layers"].reverse()
    assert original != offline.inspect_image("fake", "arm64")
    monkeypatch.setenv("DOCKER_HOST", "https://docker.example.org")
    with pytest.raises(offline.Invalid):
        offline.local_engine("arm64")


def test_version_two_pins_the_offline_planner_and_preserves_v1(tmp_path):
    source, data = package(tmp_path / "servers")
    folder = source.parent
    assert offline.verified(folder, include_images=True) == data
    page = folder / "plan.html"
    page.write_text("offline")
    added = {
        **data,
        "format": "servers.v2",
        "files": {**data["files"], "plan.html": digest("offline")},
    }
    source.write_text(json.dumps({**added, "format": "servers.v1"}))
    with pytest.raises(offline.Invalid):
        offline.manifest(source)
    source.write_text(json.dumps(added))
    assert offline.verified(folder, include_images=True) == added
    assert offline.references(added) == offline.references(data)
    page.write_text("unexpected")
    with pytest.raises(offline.Invalid, match="plan.html"):
        offline.verified(folder, include_images=True)
    page.unlink()
    with pytest.raises(offline.Invalid):
        offline.verified(folder, include_images=True)
