import json
import os
import time
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from common.files import private
from control.watch import credentials, poll
from deploy.company.certificates import endpoint
from deploy.company.health import inspect
from deploy.company.layout import check, create
from deploy.company.plan import NODES, Deployment
from tests.deployment_fixture import catalog, fixture, issuer, pair, plan
from tests.test_company import DEMO


def test_plan_validates_domains_identities_and_templates():
    sample = plan()
    for change in (
        {"environment": "development"},
        {"uid": 0},
        {"gid": -1},
        {"administrator": "Bad Name"},
        {"east": sample["west"]},
        {"east": "127.0.0.1"},
        {"east": "::1/128"},
        {"east": "bad value\nadmin"},
        {"application": sample["point"]},
        {"point": "registry.example.org/cabinet:latest"},
        {"point": "registry.example.org/point@sha256:" + "a" * 64},
        {"point": "local/name@sha256:" + sample["point"][-64:]},
        {"database": {"host": "db.example.org", "owner": "nd_worker"}},
        {"site": {**sample["site"], "alpha": "https://a.example.org:8080"}},
        {"site": {**sample["site"], "organization": "NO"}},
        {"database": {"host": "localhost"}},
        {"extra": "password"},
    ):
        with pytest.raises(ValidationError):
            Deployment.model_validate({**sample, **change})


def test_separated_materials_and_damage_detection(tmp_path):
    source, inputs, root = fixture(tmp_path)
    days = create(source, inputs, root)
    assert days.keys() == {"cabinet", "alpha", "beta"} and min(days.values()) >= 38
    assert check(root) == days
    with pytest.raises(FileExistsError):
        create(source, inputs, root)
    for node in NODES:
        for path in (root / node).rglob("*"):
            if os.name != "nt":
                assert path.stat().st_mode & 0o077 == 0
        config = (root / node / "compose.yaml").read_text()
        assert "$" not in config and "sha256:" in config
    assert not (root / "east" / "secrets/vault").exists()
    assert not (root / "alpha" / "secrets/api-db").exists()
    assert not (root / "cabinet" / "secrets/witnesses").exists()
    assert not (root / "cabinet" / "secrets/owner").exists()
    secret = root / "east/secrets/witness"
    east = secret.read_bytes()
    secret.write_bytes((root / "west/secrets/witness").read_bytes())
    with pytest.raises(ValueError):
        check(root)
    secret.write_bytes(east)
    config = root / "beta/compose.yaml"
    config.write_text(config.read_text().replace("staging", "production"))
    with pytest.raises(ValueError):
        check(root)


def test_reject_tls_confusion_and_partial_output(tmp_path):
    source, inputs, root = fixture(tmp_path)
    (inputs / "cabinet.key").write_bytes((inputs / "beta.key").read_bytes())
    with pytest.raises(ValueError):
        create(source, inputs, root)
    assert not root.exists()
    ca = issuer()
    cert, key = pair(ca, "*.example.org")
    assert endpoint("care.example.org", cert, key)[0] > 0
    with pytest.raises(ValueError):
        endpoint("care.example.net", cert, key)
    with pytest.raises(ValueError):
        endpoint("care.example.org", *pair(ca, "care.example.org", -1))
    with pytest.raises(ValueError):
        endpoint("care.example.org", cert + key, key)
    with pytest.raises(ValueError):
        endpoint("care.example.org", cert, pair(ca, "care.example.org")[1])
    private(inputs / "copy", cert)
    if os.name != "nt":
        (inputs / "beta.key").chmod(0o644)
        with pytest.raises(ValueError):
            create(source, inputs, root)
        assert not root.exists()


def test_witness_keys_are_scoped_by_origin(tmp_path):
    config, inputs, root = fixture(tmp_path)
    create(config, inputs, root)
    signed = {}

    def receive(request):
        if request.method == "POST":
            signed[request.url.host] = request.headers["authorization"]
        return httpx.Response(204)

    with httpx.Client(transport=httpx.MockTransport(receive)) as client:
        for label in ("east", "west"):
            value = (root / label / "secrets/witness").read_text()
            assert (
                poll(client, ("https://a.example.org", "https://b.example.org"), label, value) == 2
            )
            assert signed["a.example.org"] != signed["b.example.org"]
            for point, host in (("alpha", "a"), ("beta", "b")):
                expected = json.loads((root / point / "secrets/witnesses").read_text())
                assert signed[host + ".example.org"] == "Bearer " + expected[label]
    for item in ("{}", "bad", json.dumps({"alpha": "z" * 48, "beta": "z" * 48})):
        with pytest.raises(ValueError):
            credentials(item)


def test_public_readiness_no_follow_no_upload():
    active = Deployment.model_validate(plan())
    online = {"site": True, "profile": True, "installers": True, "alpha": True, "beta": True}
    paths = []

    def receive(request):
        paths.append(request.url.host)
        assert request.method in {"GET", "HEAD"} and "authorization" not in request.headers
        if request.url.path == "/install/company.json":
            return httpx.Response(
                200,
                json={
                    "format": "company.v1",
                    "installation": str(uuid4()),
                    "site": plan()["site"],
                    "profile": DEMO,
                    "revision": 1,
                    "report_days": 3,
                    "grant_seconds": 60,
                    "allowed_clients": ["0.2.0"],
                },
            )
        if request.url.path == "/install/info.json":
            return httpx.Response(
                200,
                json={
                    "point": active.site.alpha,
                    "channel": "stable",
                    "version": "0.2.0",
                    "publisher": "Test",
                    "fingerprint": "f" * 64,
                    "artifacts": [
                        {
                            "target": "macos-aarch64",
                            "size": 512,
                            "file": "NetDoctor-0.2.0-macos-aarch64.dmg",
                            "sha256": "a" * 64,
                        }
                    ],
                },
            )
        assert request.url.path == "/v1/ping"
        return httpx.Response(
            204,
            headers={
                "X-ND-Alpha": "up",
                "X-ND-Beta": "up",
                "X-ND-Until": str(int(time.time()) + 45),
            },
        )

    with httpx.Client(transport=httpx.MockTransport(receive)) as client:
        assert inspect(active, client) == online
    assert paths == ["care.example.org", "care.example.org", "a.example.org", "b.example.org"]

    def redirect(request):
        return httpx.Response(301, headers={"Location": "https://unrelated.example.org"})

    with httpx.Client(transport=httpx.MockTransport(redirect)) as client:
        assert not any(inspect(active, client).values())


def test_catalog_requires_stable_trusted_source_and_each_artifact(tmp_path):
    source, inputs, root = fixture(tmp_path)
    publication, key = catalog(tmp_path)
    with pytest.raises(ValueError):
        create(source, inputs, root, catalog=publication)
    private(publication / "untrusted.hex", key.read_bytes())
    with pytest.raises(ValueError):
        create(source, inputs, root, catalog=publication, trust=publication / "untrusted.hex")
    create(source, inputs, root, catalog=publication, trust=key)
    assert check(root)
    assert not (root / "cabinet/publication/untrusted.hex").exists()
    assert "ND_PUBLICATION_KEY" in (root / "cabinet/compose.publish.yaml").read_text()
    with pytest.raises(ValueError):
        create(source, inputs, tmp_path / "next", previous=root)
    next((root / "cabinet/publication").glob("*.exe")).write_bytes(b"edited")
    with pytest.raises(ValueError):
        check(root)
    test, trust = catalog(tmp_path / "lab", "test")
    with pytest.raises(ValueError):
        create(source, inputs, tmp_path / "next", catalog=test, trust=trust)


def test_replace_certificates_and_retain_application_secrets(tmp_path):
    source, inputs, root = fixture(tmp_path)
    create(source, inputs, root)
    plan2, new_inputs, next_root = fixture(tmp_path / "new")
    create(plan2, new_inputs, next_root, previous=root)
    assert check(next_root)
    for name in (
        "cabinet/secrets/api-db",
        "cabinet/secrets/worker-db",
        "cabinet/secrets/vault",
        "alpha/secrets/witnesses",
        "west/secrets/witness",
    ):
        assert (root / name).read_bytes() == (next_root / name).read_bytes()
    for name in ("cabinet/secrets/ca", "cabinet/secrets/tls-key", "beta/secrets/tls-key"):
        assert (root / name).read_bytes() != (next_root / name).read_bytes()
    for change in (
        {"environment": "production"},
        {"site": {**plan()["site"], "organization": "different"}},
        {"database": {"host": "old.example.org"}},
    ):
        plan2.write_text(json.dumps({**plan(), **change}))
        with pytest.raises(ValueError):
            create(plan2, new_inputs, tmp_path / "copy", previous=root)
        assert not (tmp_path / "copy").exists()


def test_wizard_and_validation_do_not_echo_secret(tmp_path, monkeypatch, capsys):
    from deploy.company.__main__ import main
    from deploy.company.plan import wizard

    sample = plan()
    answers = iter(
        [
            "",
            "north",
            "care.example.org",
            "a.example.org",
            "b.example.org",
            "",
            "db.example.org",
            "",
            "",
            "",
            sample["east"],
            sample["west"],
            sample["application"],
            sample["point"],
        ]
    )
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert wizard() == Deployment.model_validate(sample)
    source, materials, root = fixture(tmp_path)
    raw = json.loads(source.read_text())
    raw["not-a-public-value"] = "never-log-this"
    source.write_text(json.dumps(raw))
    monkeypatch.setattr(
        "sys.argv",
        [
            "deploy.company",
            "prepare",
            "--plan",
            str(source),
            "--certificates",
            str(materials),
            "--out",
            str(root),
        ],
    )
    with pytest.raises(SystemExit) as failure:
        main()
    output = capsys.readouterr()
    assert all(
        value not in str(failure.value) + output.out + output.err
        for value in ("not-a-public-value", "never-log-this")
    )
    assert not root.exists()


def test_ticket_setup_only_allows_the_same_company_and_origin(tmp_path):
    import secrets

    source, inputs, root = fixture(tmp_path)
    endpoint = "https://desk.example.org"
    content = tmp_path / "tickets"
    private(content, b"{}")
    access = secrets.token_urlsafe(34)

    def partner(slug="north", url=endpoint, key=access):
        return json.dumps({slug: {"origin": url, "access": key}}).encode()

    for incorrect in (
        b"{}",
        b'{"north":1}',
        b'{"north":{"origin":false,"access":"bad"}}',
        b'{"north":{},"north":{}}',
        partner("south"),
        partner(url="http://127.0.0.1:8710"),
        partner(url="https://care.example.org"),
        partner(url="https://desk.example.org/path"),
        partner(key="tiny"),
    ):
        content.write_bytes(incorrect)
        with pytest.raises(ValueError):
            create(source, inputs, root, partner_file=content)
        assert not root.exists()
    content.write_bytes(partner())
    create(source, inputs, root, partner_file=content)
    assert check(root)
    assert [
        file.relative_to(root).as_posix()
        for file in root.rglob("*")
        if file.is_file() and access.encode() in file.read_bytes()
    ] == ["cabinet/secrets/partners"]
    next_root = tmp_path / "another"
    content.write_bytes(partner(url="https://other.example.org"))
    with pytest.raises(ValueError, match="смены получателя"):
        create(source, inputs, next_root, previous=root, partner_file=content)
    content.write_bytes(partner(key=secrets.token_urlsafe(34)))
    create(source, inputs, next_root, previous=root, partner_file=content)
    assert check(next_root)
    assert (next_root / "cabinet/secrets/partners").read_bytes() == content.read_bytes()
    assert (root / "cabinet/secrets/partners").read_bytes() == partner()
