import secrets
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from ..domain import Invitation, Rejected, Role, Staff
from . import Service

WINDOWS = {"day": 1, "week": 7, "month": 30}
PAGE = 25


class Team:
    def __init__(self, core: Service):
        self.core = core

    def read(self, token: str) -> dict[str, Any]:
        with self.core.authorized(token, Role.ADMIN) as (tx, actor):
            return tx.team(actor.org, self.core.now())

    def activity(
        self, token: str, interval: str, category: str, login: str | None, cursor: str | None
    ) -> dict[str, Any]:
        with self.core.authorized(token, Role.ADMIN) as (tx, actor):
            now = self.core.now()
            since = now - timedelta(days=WINDOWS[interval])
            context = ["activity.v1", str(actor.org), str(actor.session), interval, category, login]
            before, sequence = None, None
            if cursor:
                page = self.core.vault.read_cursor(cursor)
                if not page or page.get("scope") != context or page["until"] <= now.timestamp():
                    raise Rejected(409, "stale_activity_page")
                before = datetime.fromisoformat(page["before"])
                sequence = page["seq"]
                since = datetime.fromisoformat(page["since"])
            rows = tx.activity(actor.org, since, category, login, before, sequence, PAGE + 1)
            more = None
            if len(rows) > PAGE:
                rows.pop()
                last = rows[-1]
                more = self.core.vault.seal(
                    {
                        "scope": context,
                        "since": since.isoformat(),
                        "before": last["at"].isoformat(),
                        "seq": last["seq"],
                        "until": int((now + timedelta(minutes=10)).timestamp()),
                    }
                ).decode("ascii")
            for row in rows:
                del row["seq"]
            accounts = tx.active_accounts(actor, now, login) if not cursor else []
            return {
                "since": since,
                "events": rows,
                "next": more,
                "accounts": accounts[:100],
                "truncated": len(accounts) > 100,
            }

    def disconnect(self, token: str, user: UUID) -> dict[str, int]:
        with self.core.authorized(token, Role.ADMIN, step=True) as (tx, actor):
            count = tx.disconnect(actor, user, self.core.now())
            if count is None:
                raise Rejected(404, "staff_not_found")
            if count:
                tx.audit(actor.org, actor.user, "staff.disconnected", user)
            return {"revoked": count}

    def policy(self, token: str, revision: int, required: bool) -> dict[str, int]:
        with self.core.authorized(token, Role.ADMIN, step=True) as (tx, actor):
            if not tx.factor_policy(actor.org, revision, required, self.core.now()):
                raise Rejected(409, "stale_policy")
            tx.audit(
                actor.org,
                actor.user,
                "team.mfa_required" if required else "team.mfa_optional",
                actor.org,
            )
            return {"revision": revision + 1}

    def invite(self, token: str, login: str, role: Role, nodes: list[str]) -> dict[str, Any]:
        with self.core.authorized(token, Role.ADMIN, step=True) as (tx, actor):
            now = self.core.now()
            invitation = Invitation(uuid4(), login, role, nodes, now + timedelta(hours=1))
            code = secrets.token_urlsafe(32)
            if not tx.reserve(actor, invitation, self.core.vault.digest("invitation", code), now):
                raise Rejected(409, "login_reserved")
            tx.audit(actor.org, actor.user, "invitation.created", invitation.id)
            return {**asdict(invitation), "code": code}

    def withdraw(self, token: str, invite: UUID) -> None:
        with self.core.authorized(token, Role.ADMIN, step=True) as (tx, actor):
            if not tx.withdraw(actor.org, invite):
                raise Rejected(404, "invitation_missing")
            tx.audit(actor.org, actor.user, "invitation.withdrawn", invite)

    def enroll(self, slug: str, code: str) -> dict[str, Any]:
        proof = self.core.vault.digest("invitation", code)
        with self.core.db.transaction() as tx:
            org = tx.organization(slug)
            now = self.core.now()
            entry = tx.pending(org, proof, now, False) if org else None
            if not org or not entry:
                raise Rejected(410, "invitation_expired")
            raw, digest, factor = self.core.vault.create_staff(entry.login)
            expires = min(entry.expires, now + timedelta(minutes=10))
            if not tx.claim(org, entry.id, digest, factor, expires):
                raise Rejected(410, "invitation_expired")
            tx.audit(org, None, "invitation.claimed", entry.id)
            return {**raw, "organization": slug, "role": entry.role, "expires": expires}

    def activate(self, slug: str, credential: str, otp: str) -> dict[str, Any]:
        self.core.limit("enrollment", credential, 5)
        digest = self.core.vault.digest("credential", credential)
        with self.core.db.transaction() as tx:
            org = tx.organization(slug)
            now = self.core.now()
            invitation = tx.pending(org, digest, now, True) if org else None
            if not org or not invitation or not invitation.factor:
                raise Rejected(410, "invitation_expired")
            if not tx.activate(org, invitation.id, digest, now):
                raise Rejected(410, "invitation_expired")
            staff = Staff(org, invitation.id, invitation.role, invitation.factor, True)
            tx.audit(org, staff.user, "staff.activated", staff.user)
            return self.core.start(tx, staff, otp, now)

    def confirm(self, token: str, otp: str) -> dict[str, datetime]:
        self.core.limit("step", token, 5)
        with self.core.db.transaction() as tx:
            now = self.core.now()
            row = tx.challenge(self.core.vault.digest("session", token), now)
            if not row:
                raise Rejected(401, "session_required")
            actor, factor, expires = row
            step = self.core.vault.verify_factor(factor, otp, now)
            if step is None or not tx.use_step(actor.org, actor.user, step):
                raise Rejected(403, "invalid_factor")
            until = min(expires, now + timedelta(minutes=5))
            tx.step(actor, until)
            tx.audit(actor.org, actor.user, "session.confirmed", actor.session)
            return {"stepped_until": until}
