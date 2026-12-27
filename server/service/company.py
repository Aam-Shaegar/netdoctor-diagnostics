from typing import Any

from common.site import Site

from ..domain import Rejected, Role
from . import Service


class Company:
    def __init__(self, core: Service, site: Site | None):
        self.core = core
        self.site = site

    def preview(self, token: str, profile: dict[str, Any]) -> dict[str, Any]:
        with self.core.authorized(token, Role.ADMIN):
            return profile

    def read(self, token: str) -> dict[str, Any]:
        with self.core.authorized(token, Role.ADMIN) as (tx, actor):
            history = tx.profiles(actor.org)
            return {
                "organization": tx.configuration(actor.org)["slug"],
                "site": self.site,
                "history": history,
            }

    def readiness(self, token: str) -> dict[str, Any]:
        with self.core.authorized(token, Role.ADMIN) as (tx, actor):
            return {**tx.readiness(actor.org), "site": self.site, "checked_at": self.core.now()}

    def save(self, token: str, revision: int, profile: dict[str, Any]) -> dict[str, int]:
        with self.core.authorized(token, Role.ADMIN, step=True) as (tx, actor):
            if not tx.save_profile(actor.org, revision, profile):
                raise Rejected(409, "stale_company")
            tx.audit(actor.org, actor.user, "company.updated", actor.org)
            return {"revision": revision + 1}

    def public(self) -> dict[str, Any] | None:
        if not self.site:
            return None
        with self.core.db.transaction() as tx:
            org = tx.organization(self.site.organization)
            if not org:
                raise Rejected(503, "site_unavailable")
            policy = tx.configuration(org)
            records = tx.profiles(org, limit=1)
            latest = records[0] if records else None
            return {
                "format": "company.v1",
                "site": self.site,
                "installation": org,
                "revision": latest["revision"] if latest else 0,
                "profile": latest["profile"] if latest else None,
                "report_days": policy["report_days"],
                "grant_seconds": policy["grant_seconds"],
                "allowed_clients": policy["allowed_clients"],
            }
