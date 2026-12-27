from pathlib import Path
from unittest.mock import patch

import pytest

from tests import native_transfer


def test_grant_rejects_foreign_path(tmp_path):
    with patch.object(native_transfer.subprocess, "check_output") as identity:
        with pytest.raises(ValueError):
            native_transfer.grant_user(tmp_path)
        identity.assert_not_called()


@pytest.mark.parametrize("record", [b"", b'"job","unknown"', b'"job","S-1-2-3:RX"'])
def test_unreadable_identity_does_not_change_permissions(tmp_path, monkeypatch, record):
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path))
    root = Path(native_transfer.tempfile.gettempdir()) / "nd-transfer-example"
    with (
        patch.object(native_transfer.subprocess, "check_output", return_value=record),
        patch.object(native_transfer.subprocess, "run") as call,
        pytest.raises(RuntimeError),
    ):
        native_transfer.grant_user(root)
    call.assert_not_called()


def test_explicit_access_only_for_current_user(tmp_path, monkeypatch):
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path))
    root = Path(native_transfer.tempfile.gettempdir()) / "nd-transfer-example"
    with (
        patch.object(
            native_transfer.subprocess, "check_output", return_value=b'"job","S-1-2-3"\r\n'
        ),
        patch.object(native_transfer.subprocess, "run") as call,
    ):
        native_transfer.grant_user(root)
    assert call.call_args.args[0] == [
        tmp_path / "System32" / "icacls.exe",
        root,
        "/grant:r",
        "*S-1-2-3:(OI)(CI)F",
    ]
    assert call.call_args.kwargs["check"] is True
