import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from release.windows_sign import Publisher, executable


@pytest.fixture
def payload(tmp_path):
    path = tmp_path / "Программа Windows.exe"
    path.write_bytes(b"MZ" + bytes(58) + (64).to_bytes(4, "little") + b"PE\0\0\x64\x86")
    return path


@pytest.fixture
def publisher(tmp_path, monkeypatch):
    monkeypatch.setenv("ND_TIMESTAMP", "https://clock.example.org/timestamp")
    return Publisher(tmp_path / "signtool.exe", tmp_path / "powershell.exe", "C" * 40)


def test_required_windows_build_environment(tmp_path, monkeypatch):
    tool = tmp_path / "SDK tools/signtool.exe"
    shell = tmp_path / "System32/WindowsPowerShell/v1.0/powershell.exe"
    for path in (tool, shell):
        path.parent.mkdir(parents=True)
        path.touch()
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path))
    monkeypatch.setenv("ND_SIGNTOOL", str(tool))
    monkeypatch.setenv("ND_WINDOWS_CERT", "e" * 40)
    with patch("release.windows_sign.sys.platform", "win32"):
        result = Publisher.load()
        assert result.certificate == "E" * 40 and result.shell == shell
        for bad in ["", "c" * 39, "q" * 40, "a" * 40 + " & exit"]:
            monkeypatch.setenv("ND_WINDOWS_CERT", bad)
            with pytest.raises(ValueError, match="ND_WINDOWS_CERT"):
                Publisher.load()
        monkeypatch.setenv("ND_SIGNTOOL", "signtool.exe")
        with pytest.raises(ValueError, match="ND_SIGNTOOL"):
            Publisher.load()


def test_windows_requires_native_publisher():
    with (
        patch("release.windows_sign.sys.platform", "darwin"),
        pytest.raises(ValueError, match="Windows"),
    ):
        Publisher.load()


@pytest.mark.parametrize(
    "endpoint",
    [
        "",
        "http://clock.example.org",
        "https://@clock.example.org",
        "https://host/path?value=1",
        "https://host:0",
        "https://host/%20",
        "https://host:99999",
        "https://...",
    ],
)
def test_timestamp_must_be_a_public_https_address(endpoint, publisher, payload, monkeypatch):
    monkeypatch.setenv("ND_TIMESTAMP", endpoint)
    with patch("release.windows_sign.subprocess.run") as run, pytest.raises(ValueError):
        publisher.sign(payload)
    run.assert_not_called()


def test_reject_bad_inputs_before_running_sdk(payload, publisher, tmp_path):
    alias = tmp_path / "other.exe"
    os.link(payload, alias)
    with patch("release.windows_sign.subprocess.run") as run:
        with pytest.raises(ValueError):
            publisher.sign(alias)
        alias.unlink()
        for content in [b"test", b"MZ" + bytes(200), payload.read_bytes()[:-2] + b"\x64\xaa"]:
            alias.write_bytes(content)
            with pytest.raises(ValueError):
                publisher.verify(alias)
        run.assert_not_called()
    if os.name == "posix":
        link = tmp_path / "link.exe"
        link.symlink_to(payload)
        with pytest.raises(ValueError):
            executable(link)


@pytest.mark.parametrize("failure", [1, 2, 3, 0])
def test_windows_sign_only_replaces_file_after_both_checks(failure, payload, publisher):
    original = payload.read_bytes()
    calls = []

    def step(argv, **kwargs):
        calls.append(argv)
        assert kwargs["check"] and kwargs["timeout"] == 120
        assert payload.read_bytes() == original
        if argv[0] == publisher.tool:
            path = argv[-1]
            assert path != payload and path.parent.parent == payload.parent
            if len(calls) == 1:
                assert argv[1:-1] == [
                    "sign",
                    "/s",
                    "My",
                    "/sha1",
                    publisher.certificate,
                    "/fd",
                    "SHA256",
                    "/tr",
                    "https://clock.example.org/timestamp",
                    "/td",
                    "SHA256",
                ]
                path.write_bytes(original + b"checked test copy")
            else:
                assert argv[1:-1] == ["verify", "/pa", "/all", "/tw"]
        else:
            assert argv[0] == publisher.shell
            assert "-NonInteractive" in argv and "-NoProfile" in argv
            assert "Get-AuthenticodeSignature -LiteralPath" in argv[-1]
            assert "SignerCertificate.Thumbprint" in argv[-1]
            assert kwargs["env"]["ND_WINDOWS_CERT"] == publisher.certificate
            assert Path(kwargs["env"]["ND_PACKAGE"]) == calls[0][-1]
        if len(calls) == failure:
            raise subprocess.CalledProcessError(2, argv)
        return subprocess.CompletedProcess(argv, 0)

    with patch("release.windows_sign.subprocess.run", side_effect=step):
        if failure:
            with pytest.raises(subprocess.CalledProcessError):
                publisher.sign(payload)
        else:
            publisher.sign(payload)
    assert payload.read_bytes() == (original if failure else original + b"checked test copy")
    assert len(calls) == (failure or 3)
    assert list(payload.parent.iterdir()) == [payload]


def test_publication_requires_selected_certificate_before_accepting_windows_exe(payload):
    from release.package import attest

    with patch("release.package.Publisher.load") as select:
        machine = select.return_value
        attest(payload, "windows-x86_64", "test")
        select.assert_not_called()
        attest(payload, "windows-x86_64", "stable")
        machine.verify.assert_called_once_with(payload)
        machine.verify.side_effect = subprocess.CalledProcessError(1, ["verify"])
        with pytest.raises(subprocess.CalledProcessError):
            attest(payload, "windows-x86_64", "stable")


def test_repeated_and_invalid_arguments_do_not_start_signing(payload):
    from release.windows_sign import main

    with patch("release.windows_sign.Publisher.load") as select:
        for second in (payload, payload.parent / "missing"):
            with (
                patch("sys.argv", ["windows_sign", "sign", str(payload), str(second)]),
                pytest.raises(SystemExit) as failure,
            ):
                main()
            assert failure.value.code == 2
        select.return_value.sign.assert_not_called()
