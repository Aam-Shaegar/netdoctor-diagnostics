from subprocess import CompletedProcess
from unittest.mock import Mock, call

import pytest

from tests.images import ensure, images


def registry(monkeypatch, *results):
    runner = Mock(side_effect=[CompletedProcess([], int(bool(msg)), stderr=msg) for msg in results])
    pause = Mock()
    monkeypatch.setattr("tests.images.subprocess.run", runner)
    monkeypatch.setattr("tests.images.time.sleep", pause)
    return runner, pause


def test_local_image_and_strict_pin(monkeypatch):
    assert set(images()) == {"node", "python", "postgres", "caddy"}
    run, pause = registry(monkeypatch, b"")
    with pytest.raises(ValueError):
        ensure("caddy:latest")
    image = images()["caddy"]
    ensure(image)
    assert run.call_args.args[0] == ["docker", "image", "inspect", image]
    assert run.call_count == 1 and not pause.called


def test_transient_pull_only(monkeypatch):
    run, pause = registry(monkeypatch, b"absent", b"error: 502 Bad Gateway", b"")
    image = images()["caddy"]
    ensure(image)
    assert run.call_count == 3
    assert run.call_args.args[0] == ["docker", "pull", "--quiet", image]
    pause.assert_called_once_with(5)


def test_pull_limits(monkeypatch):
    run, pause = registry(monkeypatch, b"absent", *[b"503 Service Unavailable"] * 3)
    with pytest.raises(RuntimeError):
        ensure(images()["postgres"])
    assert run.call_count == 4 and pause.call_args_list == [call(5), call(10)]


@pytest.mark.parametrize("reason", [b"unauthorized", b"invalid digest", b"not found"])
def test_failed_registry_no_diagnostics_leak(monkeypatch, reason):
    run, pause = registry(monkeypatch, b"absent", reason)
    with pytest.raises(RuntimeError) as error:
        ensure(images()["node"])
    assert reason.decode() not in str(error.value)
    assert run.call_count == 2 and not pause.called
