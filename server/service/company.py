from typing import Any
from uuid import UUID

from common.site import Site

from ..domain import Policy, Rejected, Role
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
            tx.lock_configuration(actor.org)
            if not tx.save_profile(actor.org, revision, profile):
                raise Rejected(409, "stale_company")
            tx.audit(actor.org, actor.user, "company.updated", actor.org)
            return {"revision": revision + 1}

    def template(self, token: str) -> dict[str, Any]:
        with self.core.authorized(token, Role.ADMIN) as (tx, actor):
            return tx.template(actor.org)

    def apply(
        self,
        token: str,
        organization: str,
        installation: UUID,
        profile_revision: int,
        policy_revision: int,
        template: dict[str, Any],
        confirm_shorter_retention: bool,
    ) -> dict[str, Any]:
        with self.core.authorized(token, Role.ADMIN, step=True) as (tx, actor):
            if actor.org != installation:
                raise Rejected(409, "wrong_company")
            tx.lock_configuration(actor.org)
            current = tx.template(actor.org)
            if current["organization"] != organization:
                raise Rejected(409, "wrong_company")
            if current["profile_revision"] != profile_revision:
                raise Rejected(409, "stale_company")
            if current["policy_revision"] != policy_revision:
                raise Rejected(409, "stale_policy")
            if current["unit"] != template["unit"]:
                raise Rejected(409, "unit_mismatch")
            profile, terms = template["profile"], template["terms"]
            if current["profile"] == profile and current["terms"] == terms:
                return current
            shorter = terms["report_days"] < current["terms"]["report_days"]
            if shorter and not confirm_shorter_retention:
                raise Rejected(422, "retention_confirmation")
            if current["profile"] != profile:
                if not tx.save_profile(actor.org, profile_revision, profile):
                    raise Rejected(409, "stale_company")
                tx.audit(actor.org, actor.user, "company.updated", actor.org)
            if current["terms"] != terms:
                existing = tx.configuration(actor.org)
                existing.pop("slug")
                for name in current["terms"]:
                    existing[name] = terms[name]
                policy = Policy(**existing)
                if not tx.change_policy(actor.org, policy):
                    raise Rejected(409, "stale_policy")
                if shorter:
                    tx.shorten(actor.org, policy.report_days)
                tx.audit(actor.org, actor.user, "policy.updated", actor.org)
            return tx.template(actor.org)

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
