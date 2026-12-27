from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from ..domain import Actor, Invitation, Pending, Role


class TeamQueries:
    conn: psycopg.Connection[tuple[Any, ...]]
    bound: UUID | None

    def activity(
        self,
        org: UUID,
        since: datetime,
        category: str,
        login: str | None,
        before: datetime | None,
        sequence: int | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT seq,at,kind,author,subject,category FROM account_activity
                WHERE org=%s AND at>=%s AND (%s='all' OR category=%s)
                AND (%s::text IS NULL OR author=%s OR subject=%s)
                AND (%s::timestamptz IS NULL OR (at,seq)<(%s,%s))
                ORDER BY at DESC,seq DESC LIMIT %s
                """,
                (
                    org,
                    since,
                    category,
                    category,
                    login,
                    login,
                    login,
                    before,
                    before,
                    sequence,
                    limit,
                ),
            ).fetchall()

    def active_accounts(
        self, actor: Actor, now: datetime, login: str | None
    ) -> list[dict[str, Any]]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT u.id,u.login,u.role,COUNT(*) AS total,
                    COUNT(*) FILTER (WHERE s.id<>%s) AS others,MAX(s.expires_at) AS latest
                FROM sessions s JOIN staff u ON (u.org,u.id)=(s.org,s.staff_id)
                WHERE s.org=%s AND s.revoked_at IS NULL AND s.expires_at>%s AND u.enabled
                AND (%s::text IS NULL OR u.login=%s)
                GROUP BY u.org,u.id ORDER BY u.login LIMIT 101
                """,
                (actor.session, actor.org, now, login, login),
            ).fetchall()

    def disconnect(self, actor: Actor, user: UUID, now: datetime) -> int | None:
        if not self.conn.execute(
            "SELECT 1 FROM staff WHERE org=%s AND id=%s FOR KEY SHARE", (actor.org, user)
        ).fetchone():
            return None
        return self.conn.execute(
            "UPDATE sessions SET revoked_at=%s WHERE org=%s AND staff_id=%s AND id<>%s "
            "AND revoked_at IS NULL AND expires_at>%s",
            (now, actor.org, user, actor.session, now),
        ).rowcount

    def team(self, org: UUID, now: datetime) -> dict[str, Any]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            settings = cursor.execute(
                "SELECT require_otp,access_revision AS revision FROM organizations WHERE id=%s",
                (org,),
            ).fetchone()
            invitations = cursor.execute(
                "SELECT id,login,role,nodes,expires_at AS expires,factor IS NOT NULL AS claimed "
                "FROM invitations WHERE org=%s AND expires_at>%s ORDER BY expires_at",
                (org, now),
            ).fetchall()
        return {"policy": settings, "invitations": invitations}

    def factor_policy(self, org: UUID, revision: int, required: bool, now: datetime) -> bool:
        changed = self.conn.execute(
            "UPDATE organizations SET require_otp=%s,access_revision=access_revision+1 "
            "WHERE id=%s AND access_revision=%s",
            (required, org, revision),
        )
        if not changed.rowcount:
            return False
        if required:
            self.conn.execute(
                "UPDATE sessions s SET revoked_at=%s FROM staff u WHERE s.org=%s "
                "AND u.org=s.org AND u.id=s.staff_id AND u.role IN ('agent','engineer') "
                "AND s.revoked_at IS NULL",
                (now, org),
            )
        return True

    def reserve(self, actor: Actor, invite: Invitation, proof: bytes, now: datetime) -> bool:
        self.conn.execute(
            "DELETE FROM invitations WHERE org=%s AND expires_at<=%s", (actor.org, now)
        )
        return (
            self.conn.execute(
                "INSERT INTO invitations(org,id,issuer,issuer_revision,login,role,nodes,digest,issued_at,expires_at) "
                "SELECT org,%s,id,revision,%s,%s,%s,%s,%s,%s FROM staff WHERE org=%s AND id=%s "
                "AND role='admin' AND enabled AND NOT EXISTS (SELECT 1 FROM staff WHERE org=%s AND login=%s) "
                "ON CONFLICT DO NOTHING",
                (
                    invite.id,
                    invite.login,
                    invite.role.value,
                    invite.nodes,
                    proof,
                    now,
                    invite.expires,
                    actor.org,
                    actor.user,
                    actor.org,
                    invite.login,
                ),
            ).rowcount
            == 1
        )

    def withdraw(self, org: UUID, invite: UUID) -> bool:
        return (
            self.conn.execute(
                "DELETE FROM invitations WHERE org=%s AND id=%s", (org, invite)
            ).rowcount
            == 1
        )

    def pending(self, org: UUID, proof: bytes, now: datetime, claimed: bool) -> Pending | None:
        row = self.conn.execute(
            "SELECT id,login,role,expires_at,factor FROM invitations "
            "WHERE org=%s AND digest=%s AND expires_at>%s AND (factor IS NOT NULL)=%s FOR UPDATE",
            (org, proof, now, claimed),
        ).fetchone()
        if not row:
            return None
        return Pending(row[0], row[1], Role(row[2]), row[3], row[4])

    def claim(self, org: UUID, invite: UUID, digest: bytes, factor: bytes, until: datetime) -> bool:
        return (
            self.conn.execute(
                "UPDATE invitations SET digest=%s,factor=%s,expires_at=%s "
                "WHERE org=%s AND id=%s AND factor IS NULL AND expires_at>= %s AND expires_at>clock_timestamp()",
                (digest, factor, until, org, invite, until),
            ).rowcount
            == 1
        )

    def activate(self, org: UUID, invite: UUID, digest: bytes, now: datetime) -> bool:
        row = self.conn.execute(
            "SELECT activate_invitation(%s,%s,%s,%s)", (org, invite, digest, now)
        ).fetchone()
        return bool(row and row[0] == invite)

    def challenge(self, proof: bytes, now: datetime) -> tuple[Actor, bytes, datetime] | None:
        row = self.conn.execute(
            "SELECT s.org,s.staff_id,u.role,s.id,s.stepped_until,u.factor,s.expires_at "
            "FROM sessions s JOIN staff u ON (u.org,u.id)=(s.org,s.staff_id) "
            "JOIN organizations o ON o.id=s.org WHERE s.token_hash=%s AND s.revoked_at IS NULL "
            "AND s.expires_at>%s AND u.enabled AND o.enabled AND (%s::uuid IS NULL OR s.org=%s) "
            "FOR UPDATE OF u,s FOR KEY SHARE OF o",
            (proof, now, self.bound, self.bound),
        ).fetchone()
        if not row:
            return None
        return Actor(row[0], row[1], Role(row[2]), row[3], row[4]), row[5], row[6]

    def step(self, actor: Actor, until: datetime) -> None:
        self.conn.execute(
            "UPDATE sessions SET stepped_until=%s WHERE id=%s AND org=%s AND staff_id=%s",
            (until, actor.session, actor.org, actor.user),
        )
