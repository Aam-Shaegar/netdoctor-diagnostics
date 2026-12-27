import secrets
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from ..domain import Actor, Case, Grant, Receipt, Rejected, Role, Staff, StoredReport, Unsealed
from ..ports import DatabasePort, Protection, Transaction
from .observations import observe

ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def utc() -> datetime:
    return datetime.now(UTC)


class Service:
    def __init__(
        self, database: DatabasePort, vault: Protection, now: Callable[[], datetime] = utc
    ):
        self.db = database
        self.vault = vault
        self.now = now

    def limit(self, name: str, subject: str, maximum: int) -> None:
        digest = self.vault.digest(f"rate/{name}", subject)
        with self.db.transaction() as tx:
            used = tx.hit(digest, int(self.now().timestamp()) // 60)
        if used > maximum:
            raise Rejected(429, "rate_limit")

    def login(
        self, organization: str, login: str, credential: str, otp: str | None
    ) -> dict[str, Any]:
        self.limit("login", organization + "/" + login, 10)
        now = self.now()
        with self.db.transaction() as tx:
            staff = tx.login(organization, login, self.vault.digest("credential", credential))
            if not staff:
                raise Rejected(401, "invalid_credentials")
            return self.start(tx, staff, otp, now)

    def start(
        self, tx: Transaction, staff: Staff, otp: str | None, now: datetime
    ) -> dict[str, Any]:
        stepped_until = None
        if staff.require_otp or staff.role in (Role.ADMIN, Role.SUPERVISOR) or otp:
            step = self.vault.verify_factor(staff.factor, otp or "", now)
            if step is None or not tx.use_step(staff.org, staff.user, step):
                raise Rejected(401, "invalid_factor")
            stepped_until = now + timedelta(minutes=5)
        token = secrets.token_urlsafe(32)
        actor = Actor(staff.org, staff.user, staff.role, uuid4(), stepped_until)
        until = now + timedelta(hours=8)
        integration = bool(tx.partner(actor.org))
        tx.start_session(actor, self.vault.digest("session", token), until)
        tx.audit(actor.org, actor.user, "session.created", actor.session)
        return {
            "token": token,
            "integration": integration,
            "role": actor.role,
            "user": actor.user,
            "expires": until,
            "stepped_until": stepped_until,
        }

    @contextmanager
    def authorized(
        self, token: str, role: Role | None = None, *, step: bool = False
    ) -> Iterator[tuple[Transaction, Actor]]:
        now = self.now()
        with self.db.transaction() as tx:
            actor = tx.identify(self.vault.digest("session", token), now)
            if not actor:
                raise Rejected(401, "session_required")
            if role and actor.role != role:
                raise Rejected(403, "role_denied")
            if step and (not actor.stepped_until or actor.stepped_until <= now):
                raise Rejected(403, "second_factor_required")
            yield tx, actor

    def logout(self, token: str) -> None:
        with self.authorized(token) as (tx, actor):
            tx.end_session(actor, self.now())
            tx.audit(actor.org, actor.user, "session.revoked", actor.session)

    def create_case(
        self, token: str, reference: str, line: str, partner: str | None = None
    ) -> Case:
        with self.authorized(token, Role.AGENT) as (tx, actor):
            if partner is not None and tx.partner(actor.org) != partner:
                raise Rejected(409, "integration_disabled")
            arm = tx.assign(actor.org, line, secrets.choice(("assisted", "usual")))
            case = tx.create_case(actor, reference, line, arm, self.now())
            if not case:
                raise Rejected(409, "duplicate_reference")
            tx.publish(case.org, case.id, "created", case.opened_at)
            tx.audit(actor.org, actor.user, "case.created", case.id)
            return case

    def cases(self, token: str) -> list[Case]:
        with self.authorized(token, Role.AGENT) as (tx, actor):
            return tx.cases(actor)

    @staticmethod
    def owned(tx: Transaction, actor: Actor, case_id: UUID, *, write: bool = False) -> Case:
        case = tx.case(actor, case_id, lock=write)
        if not case or case.org != actor.org or case.owner != actor.user:
            raise Rejected(404, "case_not_found")
        if write and case.status not in {"open", "escalated"}:
            raise Rejected(409, "case_closed")
        return case

    def detail(self, token: str, case_id: UUID) -> dict[str, Any]:
        with self.authorized(token, Role.AGENT) as (tx, actor):
            case = self.owned(tx, actor, case_id)
            reports = tx.reports(actor, case_id, self.now())
            for report in reports:
                report["summary"] = self.vault.open(report.pop("body"))
            tx.audit(actor.org, actor.user, "case.read", case.id)
            return {
                "case": case,
                "reports": reports,
                "grants": tx.outstanding(case, self.now())
                if case.status in {"open", "escalated"}
                else [],
                "events": tx.history(case),
                "incidents": tx.linked_incidents(case, self.now()),
            }

    def issue(self, token: str, case_id: UUID, seconds: int) -> dict[str, Any]:
        self.limit("issue", token, 20)
        with self.authorized(token, Role.AGENT) as (tx, actor):
            case = self.owned(tx, actor, case_id, write=True)
            if case.arm == "usual":
                raise Rejected(403, "usual_care")
            maximum, days = tx.policy(actor.org)
            expiry = self.now() + timedelta(seconds=min(maximum, seconds))
            grant = Grant(uuid4(), actor.org, case_id, expiry, 0, False, days)
            for _ in range(4):
                code = "".join(secrets.choice(ALPHABET) for _ in range(12))
                if tx.issue(
                    grant,
                    self.vault.digest("grant", code),
                    self.vault.digest("prefix", code[:6]).hex(),
                ):
                    tx.audit(actor.org, actor.user, "grant.issued", grant.id)
                    return {"id": grant.id, "expires": expiry, "code": code}
            raise Rejected(503, "retry_later")

    def cancel(self, token: str, grant_id: UUID) -> None:
        with self.authorized(token, Role.AGENT) as (tx, actor):
            if not tx.cancel(actor, grant_id, self.now()):
                raise Rejected(404, "grant_not_found")
            tx.audit(actor.org, actor.user, "grant.revoked", grant_id)

    def share(self, incoming: Unsealed) -> Receipt:
        if not incoming.support:
            raise Rejected(403, "support_consent_required")
        with self.db.transaction() as tx:
            replay = tx.replay(incoming.operation)
            now = self.now()
            if replay:
                receipt, old_digest = replay
                if not secrets.compare_digest(old_digest, incoming.fingerprint):
                    raise Rejected(409, "idempotency_conflict")
                if receipt.status != "linked" or receipt.expires_ms <= int(now.timestamp() * 1000):
                    raise Rejected(410, "receipt_expired")
                return receipt
            if tx.blocked(incoming.operation):
                raise Rejected(410, "operation_cancelled")
            if not now < incoming.permission_expires <= now + timedelta(seconds=610):
                raise Rejected(410, "grant_expired")
            entry = tx.lookup(self.vault.digest("prefix", incoming.code[:6]).hex(), now)
            if not entry or entry[0].consumed:
                raise Rejected(410, "grant_expired")
            grant, proof = entry
            if secrets.compare_digest(proof, self.vault.digest("grant", incoming.code)):
                if not tx.open_case(grant, incoming.client):
                    raise Rejected(410, "case_closed")
                now = self.now()
                if min(grant.expires, incoming.permission_expires) <= now:
                    raise Rejected(410, "grant_expired")
                _, current_days = tx.policy(grant.org)
                report = StoredReport(
                    grant,
                    incoming.operation,
                    incoming.fingerprint,
                    incoming.session,
                    self.vault.digest("revoke", incoming.revoke_key),
                    now,
                    now
                    + timedelta(
                        days=min(
                            grant.retention_days, current_days, incoming.max_retention_days or 14
                        )
                    ),
                    self.vault.seal(incoming.summary),
                    incoming.training,
                )

                receipt = tx.store_report(report)
                tx.record_service(grant, receipt, observe(incoming.summary), now, incoming.client)
                tx.publish(grant.org, grant.case, "linked", now, incoming.summary["hour_utc"])
                tx.audit(grant.org, None, "report.linked", receipt.id)
                return receipt
            tx.failed_attempt(grant)
            tx.audit(grant.org, None, "grant.rejected", grant.id)
        raise Rejected(410, "grant_expired")

    def locate(self, operation: UUID, key: str) -> Receipt:
        with self.db.transaction() as tx:
            receipt = tx.locate(operation, self.vault.digest("revoke", key), self.now())
            if not receipt:
                raise Rejected(404, "receipt_not_found")
            return receipt

    def abort(self, operation: UUID, key: str) -> None:
        digest = self.vault.digest("revoke", key)
        with self.db.transaction() as tx:
            previous = tx.replay(operation)
            now = self.now()
            if previous:
                org = tx.revoke(previous[0].id, digest, now, True)
                if not org:
                    raise Rejected(404, "receipt_not_found")
                tx.audit(org, None, "report.erased", previous[0].id)
            else:
                tx.block(operation, digest, now + timedelta(seconds=610))

    def revoke(self, receipt_id: UUID, key: str, *, erase: bool) -> None:
        with self.db.transaction() as tx:
            org = tx.revoke(receipt_id, self.vault.digest("revoke", key), self.now(), erase)
            if not org:
                raise Rejected(404, "receipt_not_found")
            tx.audit(org, None, "report.erased" if erase else "report.revoked", receipt_id)

    def purge(self) -> int:
        with self.db.transaction() as tx:
            return tx.purge(self.now())
