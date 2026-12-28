import pytest
from cryptography.exceptions import InvalidSignature

from common.publication import Publication
from release.combine import combine
from tests.install import parts


def test_combine_signed_parts_without_copying_unlisted_files(tmp_path):
    opts = parts(tmp_path)
    (opts["windows"] / "unlisted").write_text("extra")
    merged = combine(**opts)
    central = opts["key"].with_suffix(".hex").read_text()
    assert merged == Publication.open(opts["root"], central, allow_test=True)
    assert [a.target for a in merged.artifacts] == ["macos-aarch64", "windows-x86_64"]
    assert {p.name for p in opts["root"].iterdir()} == set(merged.contents)
    assert len(merged.contents) == 4
    for part, file in zip(("macos", "windows"), merged.artifacts, strict=True):
        assert merged.contents[file.file] == (opts[part] / file.file).read_bytes()
    with pytest.raises(ValueError):
        Publication.open(opts["root"], central)
    with pytest.raises(InvalidSignature):
        Publication.open(opts["root"], opts["macos_trust"].read_text(), allow_test=True)
    with pytest.raises(ValueError):
        combine(**opts)
    assert Publication.open(opts["root"], central, allow_test=True) == merged


@pytest.mark.parametrize(
    "change",
    [
        "version",
        "channel",
        "publisher",
        "wrong_key",
        "replace",
        "signature",
        "unexpected_platform",
        "shared_key",
        "central",
        "nested",
        "incoming_key",
        "missing",
    ],
)
def test_failed_assembly_never_publishes(tmp_path, change):
    opts = parts(tmp_path)
    mac = opts["macos"]
    win = opts["windows"]
    if change == "version":
        opts["version"] = "0.2.1"
    if change == "channel":
        opts["channel"] = "stable"
    if change == "publisher":
        opts["publisher"] = "Иная служба"
    if change == "wrong_key":
        opts["macos_trust"] = opts["windows_trust"]
    if change == "replace":
        path = next(win.glob("*.exe"))
        path.write_bytes(path.read_bytes()[:-1] + b"b")
    if change == "signature":
        (win / "catalog.sig").write_bytes((mac / "catalog.sig").read_bytes())
    if change == "unexpected_platform":
        opts["windows"] = mac
        opts["macos"] = win
        opts["macos_trust"], opts["windows_trust"] = opts["windows_trust"], opts["macos_trust"]
    if change == "shared_key":
        opts["windows_trust"] = opts["macos_trust"]
    if change == "central":
        opts["key"] = opts["windows_trust"].with_suffix(".key")
    if change == "nested":
        opts["root"] = opts["macos"] / "delivery"
    if change == "incoming_key":
        trusted = win / "public.hex"
        trusted.write_bytes(opts["windows_trust"].read_bytes())
        opts["windows_trust"] = trusted
    if change == "missing":
        (win / "catalog.sig").unlink()
    with pytest.raises((ValueError, InvalidSignature)):
        combine(**opts)
    assert not opts["root"].exists()
