from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import psycopg

from ..domain import Actor, Case, Grant, Receipt, Rejected, Role, Staff, StoredReport
from .accounting import Accounting
from .dispatch import DispatchQueries
from .operations import OperationsQueries
from .team import TeamQueries


def millis(when: datetime) -> int:
    return int(when.timestamp() * 1000)


class Queries(Accounting, DispatchQueries, OperationsQueries, TeamQueries):
    def __init__(self, conn: psycopg.Connection[tuple[Any, ...]], bound: UUID | None = None):
        self.conn = conn
        self.bound = bound

    def organization(self, slug: str) -> UUID | None:
        row = self.conn.execute(
            "SELECT id FROM organizations WHERE slug=%s AND enabled FOR KEY SHARE",
            (slug,),
        ).fetchone()
        if not row or (self.bound and row[0] != self.bound):
            return None
        self.tenant(row[0])
        return row[0]

    def tenant(self, org: UUID) -> None:
        self.conn.execute("SELECT set_config('netdoctor.org',%s,true)", (str(org),))

    def audit(self, org: UUID, actor: UUID | None, kind: str, obj: UUID) -> None:
        self.conn.execute(
            "INSERT INTO audit_events(org,actor,kind,object_id) VALUES(%s,%s,%s,%s)",
            (org, actor, kind, obj),
        )

    def hit(self, scope: bytes, minute: int) -> int:
        row = self.conn.execute(
            "INSERT INTO rate_buckets(scope,minute,used) VALUES (%s,%s,1) "
            "ON CONFLICT(scope,minute) DO UPDATE SET used=rate_buckets.used+1 RETURNING used",
            (scope, minute),
        ).fetchone()
        if not row:
            raise RuntimeError("Не записано ограничение частоты")
        return int(row[0])

    def login(self, org: str, name: str, proof: bytes) -> Staff | None:
        row = self.conn.execute(
            "SELECT s.org,s.id,s.role,s.factor,o.require_otp FROM staff s JOIN organizations o ON o.id=s.org "
            "WHERE o.slug=%s AND s.login=%s AND s.credential=%s AND s.enabled AND o.enabled "
            "AND (%s::uuid IS NULL OR s.org=%s) FOR UPDATE OF s FOR SHARE OF o",
            (org, name, proof, self.bound, self.bound),
        ).fetchone()
        return Staff(row[0], row[1], Role(row[2]), row[3], row[4]) if row else None

    def use_step(self, org: UUID, user: UUID, counter: int) -> bool:
        return (
            self.conn.execute(
                "UPDATE staff SET last_step=%s WHERE org=%s AND id=%s AND enabled AND last_step<%s",
                (counter, org, user, counter),
            ).rowcount
            == 1
        )

    def start_session(self, actor: Actor, digest: bytes, until: datetime) -> None:
        self.conn.execute(
            "INSERT INTO sessions(id,org,staff_id,token_hash,expires_at,stepped_until) "
            "VALUES(%s,%s,%s,%s,%s,%s)",
            (actor.session, actor.org, actor.user, digest, until, actor.stepped_until),
        )

    def identify(self, digest: bytes, now: datetime) -> Actor | None:
        row = self.conn.execute(
            "SELECT s.org,s.staff_id,u.role,s.id,s.stepped_until "
            "FROM sessions s JOIN staff u ON (u.org,u.id)=(s.org,s.staff_id) "
            "JOIN organizations o ON o.id=s.org WHERE s.token_hash=%s AND s.revoked_at IS NULL "
            "AND s.expires_at>%s AND u.enabled AND o.enabled "
            "AND (%s::uuid IS NULL OR s.org=%s) FOR SHARE OF s,u FOR KEY SHARE OF o",
            (digest, now, self.bound, self.bound),
        ).fetchone()
        if not row:
            return None
        self.tenant(row[0])
        return Actor(row[0], row[1], Role(row[2]), row[3], row[4])

    def end_session(self, actor: Actor, now: datetime) -> None:
        self.conn.execute(
            "UPDATE sessions SET revoked_at=%s WHERE org=%s AND id=%s AND staff_id=%s",
            (now, actor.org, actor.session, actor.user),
        )

    def policy(self, org: UUID) -> tuple[int, int]:
        row = self.conn.execute(
            "SELECT grant_seconds,report_days FROM organizations WHERE id=%s AND enabled", (org,)
        ).fetchone()
        if not row:
            raise RuntimeError("Организация отключена")
        return int(row[0]), int(row[1])

    def create_case(
        self, actor: Actor, reference: str, line: str, arm: str, now: datetime
    ) -> Case | None:
        row = self.conn.execute(
            "INSERT INTO cases(org,id,owner_id,reference,line,arm,opened_at) VALUES(%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT(org,reference) DO NOTHING RETURNING id,org,owner_id,reference,line,status,version,arm,opened_at",
            (actor.org, uuid4(), actor.user, reference, line, arm, now),
        ).fetchone()
        return Case(*row) if row else None

    def case(self, actor: Actor, case_id: UUID, *, lock: bool = False) -> Case | None:
        sql = "SELECT id,org,owner_id,reference,line,status,version,arm,opened_at FROM cases WHERE org=%s AND id=%s AND owner_id=%s"
        row = self.conn.execute(
            sql + (" FOR UPDATE" if lock else ""), (actor.org, case_id, actor.user)
        ).fetchone()
        return Case(*row) if row else None

    def cases(self, actor: Actor) -> list[Case]:
        return [
            Case(*row)
            for row in self.conn.execute(
                "SELECT id,org,owner_id,reference,line,status,version,arm,opened_at FROM cases "
                "WHERE org=%s AND owner_id=%s ORDER BY opened_at DESC LIMIT 100",
                (actor.org, actor.user),
            )
        ]

    def issue(self, grant: Grant, digest: bytes, prefix: str) -> bool:
        return (
            self.conn.execute(
                "INSERT INTO grants(id,org,case_id,expires_at,prefix,digest) VALUES(%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT(prefix) DO NOTHING",
                (grant.id, grant.org, grant.case, grant.expires, prefix, digest),
            ).rowcount
            == 1
        )

    def outstanding(self, case: Case, now: datetime) -> list[dict[str, Any]]:
        return [
            {"id": row[0], "expires": row[1]}
            for row in self.conn.execute(
                "SELECT id,expires_at FROM grants WHERE org=%s AND case_id=%s AND attempts<5 "
                "AND expires_at>%s AND revoked_at IS NULL AND consumed_at IS NULL ORDER BY expires_at DESC",
                (case.org, case.id, now),
            )
        ]

    def cancel(self, actor: Actor, grant_id: UUID, now: datetime) -> bool:
        return (
            self.conn.execute(
                "UPDATE grants g SET revoked_at=%s FROM cases c WHERE (c.org,c.id)=(g.org,g.case_id) "
                "AND c.org=%s AND c.owner_id=%s AND g.id=%s AND g.consumed_at IS NULL",
                (now, actor.org, actor.user, grant_id),
            ).rowcount
            == 1
        )

    def lookup(self, prefix: str, now: datetime) -> tuple[Grant, bytes] | None:
        row = self.conn.execute(
            "SELECT g.id,g.org,g.case_id,g.expires_at,g.attempts,g.consumed_at IS NOT NULL,"
            "o.report_days,g.digest FROM grants g JOIN organizations o ON g.org=o.id "
            "WHERE g.prefix=%s AND g.revoked_at IS NULL AND g.expires_at>%s "
            "AND g.attempts<5 AND o.enabled AND (%s::uuid IS NULL OR g.org=%s) FOR UPDATE OF g",
            (prefix, now, self.bound, self.bound),
        ).fetchone()
        return (Grant(*row[:-1]), row[-1]) if row else None

    def failed_attempt(self, grant: Grant) -> None:
        self.conn.execute(
            "UPDATE grants SET attempts=attempts+1 WHERE id=%s AND org=%s AND attempts<5",
            (grant.id, grant.org),
        )

    def open_case(self, grant: Grant, client: str) -> bool:
        self.tenant(grant.org)
        return bool(
            self.conn.execute(
                "SELECT 1 FROM cases c JOIN organizations o ON o.id=c.org WHERE c.org=%s AND c.id=%s AND c.status IN ('open','escalated') AND c.arm<>'usual' AND %s=ANY(o.allowed_clients) AND o.enabled FOR UPDATE OF c FOR SHARE OF o",
                (grant.org, grant.case, client),
            ).fetchone()
        )

    def replay(self, key: UUID) -> tuple[Receipt, bytes] | None:
        self.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,741))", (str(key),))
        row = self.conn.execute(
            "SELECT id,expires_at,fingerprint,revoked_at IS NULL AND erased_at IS NULL,org "
            "FROM receipts WHERE operation=%s FOR UPDATE",
            (key,),
        ).fetchone()
        if not row:
            return None
        if self.bound and row[4] != self.bound:
            raise Rejected(409, "idempotency_conflict")
        return Receipt(row[0], millis(row[1]), "linked" if row[3] else "revoked"), row[2]

    def blocked(self, operation: UUID) -> bool:
        return bool(
            self.conn.execute(
                "SELECT 1 FROM cancelled_operations WHERE operation=%s", (operation,)
            ).fetchone()
        )

    def locate(self, operation: UUID, digest: bytes, now: datetime) -> Receipt | None:
        row = self.conn.execute(
            "SELECT id,expires_at,revoked_at IS NULL FROM receipts WHERE operation=%s AND revoke_hash=%s AND erased_at IS NULL AND expires_at>%s "
            "AND (%s::uuid IS NULL OR org=%s)",
            (operation, digest, now, self.bound, self.bound),
        ).fetchone()
        return Receipt(row[0], millis(row[1]), "linked" if row[2] else "revoked") if row else None

    def block(self, operation: UUID, digest: bytes, until: datetime) -> None:
        self.conn.execute(
            "INSERT INTO cancelled_operations(operation,revoke_hash,expires_at) VALUES(%s,%s,%s) ON CONFLICT(operation) DO NOTHING",
            (operation, digest, until),
        )

    def store_report(self, report: StoredReport) -> Receipt:
        grant = report.grant
        receipt = uuid4()
        self.conn.execute(
            "UPDATE grants SET consumed_at=%s WHERE id=%s AND org=%s",
            (report.received, grant.id, grant.org),
        )
        self.conn.execute(
            "INSERT INTO receipts(id,org,case_id,grant_id,session_id,operation,fingerprint,"
            "revoke_hash,received_at,expires_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                receipt,
                grant.org,
                grant.case,
                grant.id,
                report.session,
                report.operation,
                report.fingerprint,
                report.revoke_hash,
                report.received,
                report.expires,
            ),
        )
        self.conn.execute(
            "INSERT INTO report_bodies(org,case_id,receipt_id,ciphertext,training) VALUES(%s,%s,%s,%s,%s)",
            (grant.org, grant.case, receipt, report.body, report.training),
        )
        return Receipt(receipt, millis(report.expires), "linked")

    def reports(self, actor: Actor, case_id: UUID, now: datetime) -> list[dict[str, Any]]:
        result = self.conn.execute(
            "SELECT r.id,r.received_at,r.expires_at,b.ciphertext FROM report_bodies b "
            "JOIN receipts r ON (r.org,r.case_id,r.id)=(b.org,b.case_id,b.receipt_id) "
            "JOIN cases c ON (c.org,c.id)=(b.org,b.case_id) "
            "WHERE c.org=%s AND c.owner_id=%s AND c.id=%s AND r.expires_at>%s "
            "AND r.revoked_at IS NULL AND r.erased_at IS NULL ORDER BY r.received_at DESC",
            (actor.org, actor.user, case_id, now),
        )
        return [
            {"id": row[0], "received": row[1], "expires": row[2], "body": row[3]} for row in result
        ]

    def revoke(self, receipt_id: UUID, digest: bytes, now: datetime, erase: bool) -> UUID | None:
        row = self.conn.execute(
            "UPDATE receipts SET revoked_at=coalesce(revoked_at,%s),"
            "erased_at=CASE WHEN %s THEN coalesce(erased_at,%s) ELSE erased_at END "
            "WHERE id=%s AND revoke_hash=%s AND (%s::uuid IS NULL OR org=%s) RETURNING org",
            (now, erase, now, receipt_id, digest, self.bound, self.bound),
        ).fetchone()
        if not row:
            return None
        self.tenant(row[0])
        self.conn.execute(
            "DELETE FROM observations WHERE org=%s AND receipt_id=%s", (row[0], receipt_id)
        )
        if erase:
            self.conn.execute(
                "DELETE FROM report_bodies WHERE org=%s AND receipt_id=%s", (row[0], receipt_id)
            )
        else:
            self.conn.execute(
                "UPDATE report_bodies SET training=false WHERE org=%s AND receipt_id=%s",
                (row[0], receipt_id),
            )
        return row[0]

    def purge(self, now: datetime) -> int:
        self.conn.execute(
            "DELETE FROM rate_buckets WHERE minute<%s", (int(now.timestamp()) // 60 - 2,)
        )
        self.conn.execute(
            "DELETE FROM sessions WHERE expires_at<=%s OR revoked_at IS NOT NULL", (now,)
        )
        removed = self.conn.execute("DELETE FROM receipts WHERE expires_at<=%s", (now,)).rowcount
        self.conn.execute(
            "DELETE FROM grants g WHERE expires_at<=%s AND NOT EXISTS "
            "(SELECT 1 FROM receipts r WHERE r.grant_id=g.id)",
            (now,),
        )
        self.conn.execute("SELECT purge_invitations()")
        self.conn.execute("DELETE FROM review_permits WHERE expires_at<=%s", (now,))
        self.conn.execute("DELETE FROM cancelled_operations WHERE expires_at<=%s", (now,))
        return removed
