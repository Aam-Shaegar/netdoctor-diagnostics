from pathlib import Path

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from common.publication import Publication, name
from release.catalog import publish
from release.package import initialize, signing_key, validate_pe
from release.paths import flags, inspect


def test_catalog_is_pinned_before_serving_and_rejects_mutation(tmp_path: Path):
    path = tmp_path / "image"
    content = b"koly" + bytes(508)
    path.write_bytes(content)
    key = Ed25519PrivateKey.generate()
    root = tmp_path / "candidate"
    public = key.public_key().public_bytes_raw().hex()
    result = publish({"macos-aarch64": path}, root, key, "Lab", "test", "0.1.0")
    assert result == Publication.open(root, public, allow_test=True)
    with pytest.raises(ValueError):
        Publication.open(root, public)
    with pytest.raises(InvalidSignature):
        Publication.open(
            root,
            Ed25519PrivateKey.generate().public_key().public_bytes_raw().hex(),
            allow_test=True,
        )
    file = result.artifacts[0].file
    expected = root / file
    expected.write_bytes(content[1:] + b"b")
    assert result.contents[file] == content
    with pytest.raises(ValueError):
        Publication.open(root, public, allow_test=True)
    (root / "catalog.json").write_bytes(b"{}")
    with pytest.raises(InvalidSignature):
        Publication.open(root, public, allow_test=True)


def test_signing_requires_new_key_and_expected_platform(tmp_path: Path):
    secret = tmp_path / "signing.key"
    initialize(secret)
    assert (
        signing_key(secret).public_key().public_bytes_raw().hex()
        == secret.with_suffix(".hex").read_text()
    )
    with pytest.raises(FileExistsError):
        initialize(secret)
    with pytest.raises(ValueError):
        validate_pe(secret)
    with pytest.raises(ValueError):
        name("../macos", "0.1.0")
    with pytest.raises(ValueError):
        name("windows-x86_64", "../../")
    root = tmp_path / "new"
    for platform in ("windows-x86_64", "macos-x86_64"):
        with pytest.raises(ValueError):
            publish(
                {platform: secret.with_suffix(".hex")},
                root,
                signing_key(secret),
                "lab",
                "test",
                "0.1.0",
            )
        assert not root.exists()


def test_build_location_is_removed_in_both_encodings(tmp_path, monkeypatch):
    folder = tmp_path / "source tree"
    folder.mkdir()
    monkeypatch.setenv("CARGO_HOME", str(folder))
    assert f"--remap-path-prefix={folder}=/build/registry" in flags().split("\x1f")
    app = tmp_path / "client"
    for encoding in ("utf-8", "utf-16-le"):
        app.write_bytes(str(folder).encode(encoding))
        with pytest.raises(ValueError, match="локальный путь"):
            inspect(app)
    app.write_bytes(b"/build/registry/source.rs")
    inspect(app)
    monkeypatch.setenv("CARGO_HOME", "bad=path")
    with pytest.raises(ValueError, match="путь сборки"):
        flags()


def test_windows_loader_detection(tmp_path: Path):
    path = tmp_path / "app"
    header = b"MZ" + bytes(58) + (64).to_bytes(4, "little")
    path.write_bytes(header + b"PE\0\0\x4c\x01")
    with pytest.raises(ValueError):
        validate_pe(path)
    path.write_bytes(header + b"PE\0\0\x64\x86")
    assert not validate_pe(path)
    path.write_bytes(path.read_bytes() + b"WebView2Loader.dll\0")
    assert validate_pe(path)
