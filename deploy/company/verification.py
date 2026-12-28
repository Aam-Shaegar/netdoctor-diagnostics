import hashlib
import json
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx

from common.publication import Publication, read
from server.transport.company import PublicCompany, Template

from . import SetupError
from .health import fetch, public_request, responsive, unique
from .layout import trusted
from .plan import POINTS, Deployment

DIST = Path(__file__).resolve().parents[2] / "dist"
REQUIRED = {"macos-aarch64", "windows-x86_64"}
PAGES = ("portal", "install")
FORMS = (("studio", "NetDoctor.html"), ("pilot", "Pilot.html"))
ASSETS = ("index.html", "app.js", "app.css", "mark.svg")
LIMIT = 4 * 1024 * 1024
ERRORS = (ValueError, KeyError, TypeError, RecursionError, OverflowError, httpx.HTTPError)


@dataclass(frozen=True)
class Expected:
    plan: Deployment
    installation: UUID
    setup: Template
    catalog: Publication | None


def reference(
    plan: Deployment,
    installation: UUID,
    setup: Path,
    *,
    services_only: bool,
    catalog: Path | None,
    trust: Path | None,
) -> Expected:
    if installation.version != 4:
        raise SetupError("Сверьте UUID установки с overview.")
    if services_only and (catalog or trust):
        raise SetupError("В режиме проверки служб пропустите --catalog и --trust.")
    if not services_only and (not catalog or not trust):
        raise SetupError("Для полной проверки нужны --catalog и --trust.")
    try:
        template = Template.model_validate(json.loads(read(setup, 65536), object_pairs_hook=unique))
    except (ValueError, TypeError, RecursionError) as error:
        raise SetupError("Проверьте экспортированный шаблон setup.v1.") from error
    verified = None
    if catalog and trust:
        if catalog.is_symlink() or trust.resolve().is_relative_to(catalog.resolve()):
            raise SetupError("Храните доверенный открытый ключ за пределами каталога.")
        verified = Publication.open(catalog, trusted(trust))
        if not REQUIRED.issubset({artifact.target for artifact in verified.artifacts}):
            raise SetupError("Для полной проверки нужны обе целевые платформы.")
    return Expected(plan, installation, template, verified)


def matches(
    client: httpx.Client, address: str, content: bytes, filename: str | None = None
) -> bool:
    deadline = time.monotonic() + 120
    with public_request(client, "GET", address, "*/*") as response:
        headers = response.headers
        if response.status_code != 200 or "content-encoding" in headers:
            return False
        if filename is not None and (
            headers.get("content-disposition") != f'attachment; filename="{filename}"'
            or headers.get("content-type") != "application/octet-stream"
        ):
            return False
        if "content-length" in headers and headers["content-length"] != str(len(content)):
            return False
        total = 0
        actual = hashlib.sha256()
        for block in response.iter_bytes():
            total += len(block)
            if total > len(content) or time.monotonic() > deadline:
                return False
            actual.update(block)
        return total == len(content) and actual.digest() == hashlib.sha256(content).digest()


def same_page(client: httpx.Client, origin: str, page: str, web: Path) -> bool:
    for asset in ASSETS:
        address = origin + "/" + page + "/" + ("" if asset == "index.html" else asset)
        if not matches(client, address, read(web / page / asset, LIMIT)):
            return False
    return True


def catalog_info(p: Publication, point: str) -> dict[str, Any]:
    return {
        "point": point,
        "channel": p.channel,
        "version": p.version,
        "publisher": p.publisher,
        "fingerprint": p.fingerprint,
        "artifacts": [asdict(a) for a in p.artifacts],
    }


def verify_site(expected: Expected, client: httpx.Client, web: Path = DIST) -> dict[str, Any]:
    site = expected.plan.site
    origin = site.service
    publication = expected.catalog
    names = ["installation", "profile", "terms", *PAGES, *(k for k, _ in FORMS), *POINTS]
    if publication:
        names.extend(["catalog", *publication.contents.keys()])
    names.append("unchanged")
    steps = dict.fromkeys(names, "skipped")

    def finish() -> dict[str, Any]:
        return {
            "format": "verification.v1",
            "scope": "distribution" if publication else "services",
            "environment": expected.plan.environment,
            "completed": datetime.now(UTC).isoformat(),
            "version": publication.version if publication else None,
            "status": "matched" if set(steps.values()) == {"ok"} else "incomplete",
            "checks": steps,
        }

    def record(key: str, ok: bool) -> bool:
        steps[key] = "ok" if ok else "failed"
        return ok

    current = "installation"
    manifest = origin + "/install/company.json"
    try:
        raw = fetch(client, manifest)
        company = PublicCompany.model_validate(raw)
        if not record(
            current, company.site == site and company.installation == expected.installation
        ):
            return finish()
        record("profile", company.revision > 0 and company.profile == expected.setup.profile)
        terms = expected.setup.terms
        record(
            "terms",
            company.report_days == terms.report_days
            and company.grant_seconds == terms.grant_seconds,
        )
    except ERRORS:
        record(current, False)
        return finish()
    for current in PAGES:
        try:
            record(current, same_page(client, origin, current, web))
        except (*ERRORS, OSError):
            record(current, False)
    for current, filename in FORMS:
        try:
            payload = read(web / current / "NetDoctor.html", LIMIT)
            record(current, matches(client, origin + "/portal/" + filename, payload, filename))
        except (*ERRORS, OSError):
            record(current, False)
    for point in POINTS:
        record(point, responsive(client, getattr(site, point)))
    if publication:
        info = origin + "/install/info.json"
        current = "catalog"
        try:
            data = fetch(client, info)
            if record(
                current,
                publication.channel == "stable"
                and publication.version in company.allowed_clients
                and data == catalog_info(publication, site.alpha),
            ):
                for current, content in publication.contents.items():
                    try:
                        record(
                            current,
                            matches(client, origin + "/downloads/" + current, content, current),
                        )
                    except ERRORS:
                        record(current, False)
        except ERRORS:
            record(current, False)
    try:
        agrees = fetch(client, manifest) == raw
        if publication:
            agrees = agrees and fetch(client, info) == catalog_info(publication, site.alpha)
        record("unchanged", agrees)
    except ERRORS:
        record("unchanged", False)
    return finish()
