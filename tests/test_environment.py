import json
import secrets

import pytest

from common.environment import managed
from common.files import private
from control.point import create_app
from control.watch import origin
from deploy.prepare import network_layout, prepare
from server.app import factory
from server.database import configured_dsn
from server.partner import Endpoint


def test_secrets_are_isolated_and_not_regenerated(tmp_path):
    base = tmp_path / "lab"
    prepare(base)
    before = (base / "keys/vault").read_bytes()
    with pytest.raises(FileExistsError):
        prepare(base)
    assert (base / "keys/vault").read_bytes() == before
    assert (base / "keys/alpha").read_bytes() != (base / "keys/beta").read_bytes()
    assert (base / "keys/nd_api").read_bytes() != (base / "keys/nd_delivery").read_bytes()
    assert all(not file.stat().st_mode & 0o077 for file in (base / "keys").iterdir())


def test_managed_rejects_mixed_sources_and_local_dependencies(monkeypatch, tmp_path):
    monkeypatch.setenv("ND_ENV", "unknown")
    with pytest.raises(ValueError):
        managed()
    monkeypatch.setenv("ND_ENV", "production")
    monkeypatch.delenv("ND_DATABASE_URL_FILE", raising=False)
    monkeypatch.setenv("ND_DATABASE_URL", "dbname=example")
    with pytest.raises(ValueError):
        configured_dsn()
    db = tmp_path / "db"
    private(db, b"host=db.example.org dbname=demo sslmode=require")
    monkeypatch.setenv("ND_DATABASE_URL_FILE", str(db))
    with pytest.raises(ValueError):
        configured_dsn()
    monkeypatch.delenv("ND_DATABASE_URL")
    with pytest.raises(ValueError):
        configured_dsn()
    db.write_bytes(
        b"host=db.example.org dbname=demo sslmode=verify-full sslrootcert=/run/secrets/ca"
    )
    assert "verify-full" in configured_dsn()
    with pytest.raises(ValueError):
        Endpoint("http://localhost", secrets.token_urlsafe(32))
    with pytest.raises(ValueError):
        origin("http://127.0.0.1:8711")
    monkeypatch.setenv("ND_WEB_POINT", "https://point.example.org")
    monkeypatch.setenv("ND_ALLOW_TEST_DOWNLOADS", "1")
    with pytest.raises(ValueError, match="тестовые"):
        factory()


def test_staging_point_requires_independent_witnesses(tmp_path, monkeypatch):
    monkeypatch.setenv("ND_ENV", "staging")
    key = tmp_path / "witness"
    monkeypatch.setenv("ND_WITNESS_FILE", str(key))
    one = {"lab": secrets.token_urlsafe(32)}
    private(key, json.dumps(one).encode())
    with pytest.raises(ValueError):
        create_app()
    key.write_text(json.dumps({**one, "second": secrets.token_urlsafe(32)}))
    monkeypatch.setenv("ND_INSTALL_ORIGIN", "https://app.example.org")
    assert create_app().title == "NetDoctor Control"


def test_private_laboratory_networks_do_not_share_an_address_pool(tmp_path):
    import ipaddress

    private_subnet = str(ipaddress.IPv4Network((10 << 24, 24)))
    layout = network_layout(private_subnet)
    segments = [
        ipaddress.IPv4Network(value["ipam"]["config"][0]["subnet"])
        for value in layout["networks"].values()
    ]
    assert len(segments) == 5
    assert all(
        not one.overlaps(other) for i, one in enumerate(segments) for other in segments[i + 1 :]
    )
    for pool in ["127.0.0.1/32", "0.0.0.0/0", "::/0", str(ipaddress.IPv4Network((34 << 24, 24)))]:
        with pytest.raises(ValueError):
            prepare(tmp_path / "lab", pool)
        assert not (tmp_path / "lab").exists()
