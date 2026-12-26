from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from ..domain import Case, PartnerFault, Rejected, Role
from ..ports import DatabasePort, TicketSystem
from . import Service, utc


class Integration:
    def __init__(self, core: Service, partner: TicketSystem):
        self.core = core
        self.partner = partner

    def import_case(self, token: str, reference: str) -> Case:
        with self.core.authorized(token, Role.AGENT) as (tx, actor):
            slug = tx.partner(actor.org)
            if not slug:
                raise Rejected(409, "integration_disabled")
        try:
            line = self.partner.lookup(slug, reference)
        except PartnerFault as exc:
            if exc.code == "ticket_missing":
                raise Rejected(404, "ticket_missing") from exc
            raise Rejected(503, "integration_unavailable") from exc
        return self.core.create_case(token, reference, line, slug)

    def status(self, token: str) -> dict[str, Any]:
        with self.core.authorized(token, Role.ADMIN) as (tx, actor):
            return {"enabled": bool(tx.partner(actor.org)), **tx.queue_status(actor.org)}

    def retry(self, token: str, event: UUID) -> None:
        with self.core.authorized(token, Role.ADMIN, step=True) as (tx, actor):
            if not tx.partner(actor.org):
                raise Rejected(409, "integration_disabled")
            if not tx.resubmit(actor.org, event, self.core.now(), True):
                raise Rejected(404, "failed_event_not_found")
            tx.audit(actor.org, actor.user, "dispatch.requeued", event)


class Dispatcher:
    def __init__(self, db: DatabasePort, partner: TicketSystem, now: Callable[[], datetime] = utc):
        self.db = db
        self.partner = partner
        self.now = now

    def step(self, slug: str) -> str:
        with self.db.transaction() as tx:
            org = tx.integration_org(slug)
            if not org:
                return "disabled"
            now = self.now()
            job = tx.lease(org, now, now + timedelta(seconds=30))
            if not job:
                return "idle"
        failure = None
        dead = False
        try:
            self.partner.deliver(slug, job.event)
        except PartnerFault as exc:
            failure = exc.code
            dead = exc.permanent or job.attempt >= 8
        when = self.now()
        if failure and not dead:
            when += timedelta(seconds=min(300, 2**job.attempt))
        with self.db.transaction() as tx:
            if tx.integration_org(slug) != org or not tx.finish_job(org, job, when, failure, dead):
                return "stale"
            state = "failed" if dead else "waiting" if failure else "delivered"
            tx.audit(org, None, "dispatch." + state, job.event.id)
            return state

    def reconcile(self, slug: str, since: datetime) -> dict[str, int]:
        with self.db.transaction() as tx:
            org = tx.integration_org(slug)
            if not org:
                return {"checked": 0, "missing": 0}
            events = tx.dispatched(org, since)
        missing = 0
        for event, version in events:
            if self.partner.exists(slug, event, version):
                continue
            with self.db.transaction() as tx:
                if tx.integration_org(slug) != org:
                    raise PartnerFault("integration_disabled")
                if tx.resubmit(org, event, self.now(), False):
                    tx.audit(org, None, "dispatch.reconciled", event)
                    missing += 1
        return {"checked": len(events), "missing": missing}
