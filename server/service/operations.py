from typing import Any
from uuid import UUID

from ..domain import Policy, Rejected, Role, StaffChange
from ..ports import TicketSystem
from . import Service

MIN_LINES = 3


class Operations:
    def __init__(self, core: Service, partner: TicketSystem):
        self.core = core
        self.partner = partner

    def settings(self, token: str) -> dict[str, Any]:
        with self.core.authorized(token, Role.ADMIN) as (tx, actor):
            data = tx.configuration(actor.org)
            slug = data.pop("slug")
            return {
                "organization": slug,
                "configured": slug in self.partner.organizations(),
                "policy": data,
                "staff": tx.directory(actor.org),
            }

    def configure(self, token: str, policy: Policy) -> dict[str, int]:
        with self.core.authorized(token, Role.ADMIN, step=True) as (tx, actor):
            current = tx.configuration(actor.org)
            if policy.integration and current["slug"] not in self.partner.organizations():
                raise Rejected(409, "partner_not_configured")
            if not tx.change_policy(actor.org, policy):
                raise Rejected(409, "stale_policy")
            if current["report_days"] > policy.report_days:
                tx.shorten(actor.org, policy.report_days)
            tx.audit(actor.org, actor.user, "policy.updated", actor.org)
            return {"revision": policy.revision + 1}

    def staff(self, token: str, user: UUID, changes: StaffChange) -> dict[str, int]:
        with self.core.authorized(token, Role.ADMIN, step=True) as (tx, actor):
            if actor.user == user or user == changes.reassign_to:
                raise Rejected(403, "self_change_denied")
            if not any(row["id"] == user for row in tx.directory(actor.org)):
                raise Rejected(404, "staff_not_found")
            if not tx.change_staff(actor.org, user, changes, self.core.now()):
                raise Rejected(409, "stale_staff")
            moved = 0
            if changes.reassign_to:
                result = tx.reassign(actor.org, user, changes.reassign_to)
                if result is None:
                    raise Rejected(422, "invalid_replacement")
                moved = result
                tx.audit(actor.org, actor.user, "cases.reassigned", changes.reassign_to)
            tx.audit(actor.org, actor.user, "staff.changed", user)
            return {"revision": changes.revision + 1, "reassigned": moved}

    def network(self, token: str) -> dict[str, Any]:
        with self.core.authorized(token, Role.ENGINEER) as (tx, actor):
            nodes = sorted(tx.nodes(actor))
            now = self.core.now()
            return {
                "nodes": nodes,
                "threshold": MIN_LINES,
                "clusters": tx.clusters(actor.org, nodes, now),
                "incidents": tx.incidents(actor.org, nodes, now),
            }

    def register(self, token: str, node: str, hour: int) -> dict[str, Any]:
        with self.core.authorized(token, Role.ENGINEER) as (tx, actor):
            if node not in tx.nodes(actor):
                raise Rejected(403, "node_denied")
            now = self.core.now()
            incident = tx.add_incident(actor, node, hour, now)
            if not incident:
                raise Rejected(409, "incident_exists")
            item = tx.incidents(actor.org, [node], now, incident)[0]
            if item["affected"] < MIN_LINES:
                raise Rejected(409, "insufficient_lines")
            tx.audit(actor.org, actor.user, "incident.created", incident)
            return item

    def restore(self, token: str, incident: UUID, version: int) -> dict[str, Any]:
        with self.core.authorized(token, Role.ENGINEER) as (tx, actor):
            now = self.core.now()
            allowed = tx.nodes(actor)
            records = tx.incidents(actor.org, allowed, now, incident)
            if not records:
                raise Rejected(404, "incident_not_found")
            item = records[0]
            if item["recovered"] < MIN_LINES or item["affected"] != item["recovered"]:
                raise Rejected(409, "recovery_unconfirmed")
            if not tx.restore(actor, incident, version, now):
                raise Rejected(409, "stale_incident")
            tx.audit(actor.org, actor.user, "incident.restored", incident)
            return {"version": version + 1, "restored_at": now}
