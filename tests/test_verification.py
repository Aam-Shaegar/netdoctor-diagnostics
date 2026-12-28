import json
import time
from dataclasses import replace
from uuid import uuid4

import httpx
import pytest
from cryptography.exceptions import InvalidSignature

from common.files import private
from deploy.company import SetupError
from deploy.company.verification import (
    ASSETS,
    FORMS,
    PAGES,
    Deployment,
    catalog_info,
    reference,
    verify_site,
)
from deploy.offline import Invalid, parameters
from tests.deployment_fixture import catalog, plan
from tests.test_company import DEMO


@pytest.fixture
def kit(tmp_path):
    setup = tmp_path / "setup.json"
    private(
        setup,
        json.dumps(
            {
                "format": "setup.v1",
                "profile": DEMO,
                "unit": None,
                "terms": {
                    "grant_seconds": 60,
                    "report_days": 7,
                    "monthly_cap": 50,
                    "setup_minor": 600,
                    "line_minor": 125,
                    "minute_minor": 1,
                    "visit_minor": 100,
                },
            }
        ).encode(),
    )
    publication, trust = catalog(tmp_path, pair=True)
    spec = Deployment.model_validate(plan())
    expected = reference(
        spec, uuid4(), setup, services_only=False, catalog=publication, trust=trust
    )
    site = spec.site
    source = {
        "site": site.model_dump(),
        "installation": str(expected.installation),
        "profile": DEMO,
        "format": "company.v1",
        "revision": 2,
        "report_days": 7,
        "grant_seconds": 60,
        "allowed_clients": ["0.2.0"],
    }
    payloads = {}
    for page in PAGES:
        for name in ASSETS:
            data = (page + "/" + name).encode()
            private(tmp_path / page / name, data)
            payloads["/" + page + "/" + ("" if name == "index.html" else name)] = (data, None)
    for folder, filename in FORMS:
        data = ("form-" + folder).encode()
        private(tmp_path / folder / "NetDoctor.html", data)
        payloads["/portal/" + filename] = (data, filename)
    for filename, data in expected.catalog.contents.items():
        payloads["/downloads/" + filename] = (data, filename)
    return expected, source, payloads, tmp_path


def execute(kit, change=None, *, services=False):
    expected, company, files, root = kit
    site = expected.plan.site
    calls = []

    def receive(request):
        assert request.method in ("GET", "HEAD")
        assert not request.content
        assert request.url.query == b""
        assert not set(request.headers) & {"authorization", "cookie", "referer"}
        assert request.headers["accept-encoding"] == "identity"
        assert request.headers["cache-control"] == "no-cache"
        path = request.url.path
        calls.append(path)
        if path == "/v1/ping":
            assert request.method == "HEAD" and request.url.host in (
                "a.example.org",
                "b.example.org",
            )
            resp = httpx.Response(
                204,
                headers={
                    "X-ND-Alpha": "up",
                    "X-ND-Beta": "up",
                    "X-ND-Until": str(int(time.time()) + 58),
                },
            )
        else:
            assert request.url.host == "care.example.org"
            if path == "/install/company.json":
                resp = httpx.Response(
                    200, json=company, headers={"Set-Cookie": "sample=ignored; Path=/"}
                )
            elif path == "/install/info.json":
                resp = httpx.Response(200, json=catalog_info(expected.catalog, site.alpha))
            else:
                data, name = files[path]
                headers = (
                    {
                        "content-disposition": f'attachment; filename="{name}"',
                        "content-type": "application/octet-stream",
                    }
                    if name
                    else {}
                )
                resp = httpx.Response(200, content=data, headers=headers)
        return change(request, resp, calls) if change else resp

    with httpx.Client(
        transport=httpx.MockTransport(receive),
        follow_redirects=True,
        cookies={"prior": "ignored"},
        auth=("sample", "ignored"),
    ) as client:
        value = verify_site(replace(expected, catalog=None) if services else expected, client, root)
    raw = json.dumps(value, ensure_ascii=False)
    assert all(
        text not in raw
        for text in (
            "example.org",
            str(expected.installation),
            expected.catalog.fingerprint,
            "sample",
            "line_minor",
            DEMO["name"],
        )
    )
    return value, calls


def test_distinct_scopes_and_real_bytes(kit):
    report, calls = execute(kit)
    assert report["status"] == "matched" and report["scope"] == "distribution"
    assert sum(p.startswith("/downloads/") for p in calls) == 4
    assert calls.count("/install/company.json") == calls.count("/install/info.json") == 2
    assert len(report["checks"]) == 15
    small, calls = execute(kit, services=True)
    assert (
        small["scope"] == "services" and small["version"] is None and small["status"] == "matched"
    )
    assert not any(p.startswith("/downloads/") or p == "/install/info.json" for p in calls)


@pytest.mark.parametrize(
    "kind", ["unknown", "replaced", "redirect", "duplicate", "larger", "timeout", "wrong_site"]
)
def test_stop_before_other_requests_on_unexpected_site(kit, kind):
    def edit(request, response, calls):
        raw = kit[1]
        if kind == "unknown":
            return httpx.Response(404)
        if kind == "replaced":
            return httpx.Response(200, json={**raw, "installation": str(uuid4())})
        if kind == "redirect":
            return httpx.Response(302, headers={"location": "https://other.example.org"})
        if kind == "duplicate":
            return httpx.Response(
                200,
                content=b'{"revision":1,' + response.content[1:],
                headers={"content-type": "application/json"},
            )
        if kind == "larger":
            return httpx.Response(
                200,
                content=response.content + b" " * 100000,
                headers={"content-type": "application/json"},
            )
        if kind == "timeout":
            raise httpx.ReadTimeout("delayed")
        return httpx.Response(
            200, json={**raw, "site": {**raw["site"], "organization": "different"}}
        )

    report, calls = execute(kit, edit)
    assert calls == ["/install/company.json"]
    assert report["status"] == "incomplete" and report["checks"]["installation"] == "failed"
    assert list(report["checks"].values()).count("skipped") == len(report["checks"]) - 1


@pytest.mark.parametrize(
    "kind",
    ["size", "hash", "attachment", "coding", "partial", "missing", "redirect", "past_deadline"],
)
def test_reject_incomplete_download_or_replacement(kit, kind, monkeypatch):
    file = kit[0].catalog.artifacts[0].file

    def edit(request, response, calls):
        if request.url.path != "/downloads/" + file:
            return response
        headers = dict(response.headers)
        if kind == "size":
            headers.pop("content-length")
            return httpx.Response(
                200, headers=headers, stream=httpx.ByteStream(response.content + b"1")
            )
        if kind == "hash":
            return httpx.Response(200, headers=headers, content=b"X" * len(response.content))
        if kind == "attachment":
            del response.headers["content-disposition"]
        if kind == "coding":
            response.headers["content-encoding"] = "gzip"
        if kind == "partial":
            return httpx.Response(200, content=response.content[:-1], headers=headers)
        if kind == "missing":
            return httpx.Response(404)
        if kind == "redirect":
            return httpx.Response(301, headers={"location": "https://different.example.org/binary"})
        if kind == "past_deadline":
            previous = time.monotonic
            monkeypatch.setattr(time, "monotonic", lambda: previous() + 360)
        return response

    report, calls = execute(kit, edit)
    assert report["status"] == "incomplete" and report["checks"][file] == "failed"
    assert calls.count("/downloads/" + file) == 1


@pytest.mark.parametrize(
    "kind",
    ["profile", "terms", "alpha", "catalog", "install", "portal", "studio", "pilot", "unchanged"],
)
def test_changed_configuration_requires_new_review(kit, kind):
    paths = {
        "install": "/install/app.css",
        "portal": "/portal/",
        "studio": "/portal/NetDoctor.html",
        "pilot": "/portal/Pilot.html",
    }

    def edit(request, response, calls):
        path = request.url.path
        if kind == "profile" and path == "/install/company.json":
            return httpx.Response(200, json={**kit[1], "profile": None})
        if kind == "terms" and path == "/install/company.json":
            return httpx.Response(200, json={**kit[1], "report_days": 6})
        if kind == "unchanged" and path == "/install/company.json" and calls.count(path) == 2:
            return httpx.Response(200, json={**kit[1], "revision": 3})
        if kind == "alpha" and request.url.host == "a.example.org":
            response.headers["x-nd-until"] = "1"
        if kind == "catalog" and path == "/install/info.json":
            return httpx.Response(200, json={**response.json(), "publisher": "another"})
        if path == paths.get(kind):
            return httpx.Response(404)
        return response

    report, calls = execute(kit, edit)
    assert report["status"] == "incomplete" and report["checks"][kind] == "failed"
    if kind == "catalog":
        assert not any(p.startswith("/downloads/") for p in calls)


def test_reference_must_be_separate_signed_and_complete(kit):
    expected, _, _, root = kit
    small, public = catalog(root / "small")
    lab, lkey = catalog(root / "test", "test", pair=True)
    for cat, trust, only in [
        (small, public, False),
        (lab, lkey, False),
        (None, None, False),
        (small, None, True),
        (None, public, True),
        (small, small / "key", False),
        (small, lkey, False),
    ]:
        with pytest.raises((ValueError, InvalidSignature)):
            reference(
                expected.plan,
                expected.installation,
                root / "setup.json",
                services_only=only,
                catalog=cat,
                trust=trust,
            )
    with pytest.raises(SetupError):
        reference(
            expected.plan,
            expected.installation,
            root / "trust.hex",
            services_only=True,
            catalog=None,
            trust=None,
        )
    invocation = parameters(
        [
            "verify-site",
            "--plan",
            "plan.json",
            "--setup",
            "local/setup.json",
            "--ca-file",
            "trust",
            "--services-only",
            "--confirm-installation",
            str(expected.installation),
        ]
    )
    assert "/workspace/local/setup.json" in invocation and "/workspace/trust" in invocation
    assert invocation[-2:] == ["--bundle", "/servers.json"]
    for field in ("--setup", "--ca-file"):
        with pytest.raises(Invalid):
            parameters(["verify-site", field, "../outside"])
