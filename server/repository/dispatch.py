from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row

from ..domain import Lease, TicketEvent


class DispatchQueries:
    conn: psycopg.Connection[tuple[Any, ...]]

    def partner(self, org: UUID) -> str | None:
        row = self.conn.execute(
            "SELECT slug FROM organizations WHERE id=%s AND enabled AND integration", (org,)
        ).fetchone()
        return row[0] if row else None

    def integration_org(self, slug: str) -> UUID | None:
        row = self.conn.execute(
            "SELECT id FROM organizations WHERE slug=%s AND enabled AND integration", (slug,)
        ).fetchone()
        if not row:
            return None
        self.conn.execute("SELECT set_config('netdoctor.org',%s,true)", (str(row[0]),))
        return row[0]

    def publish(
        self,
        org: UUID,
        case: UUID,
        kind: str,
        now: datetime,
        hour: int | None = None,
        resolution: str | None = None,
    ) -> None:
        self.conn.execute(
            "INSERT INTO dispatch(org,case_id,id,version,kind,occurred_at,ready_at,hour_utc,resolution) "
            "SELECT org,id,%s,coalesce((SELECT max(d.version) FROM dispatch d WHERE d.org=c.org AND d.case_id=c.id),0)+1,"
            "%s,%s,%s,%s,%s FROM cases c WHERE org=%s AND id=%s AND EXISTS (SELECT 1 FROM organizations o WHERE o.id=c.org AND o.enabled AND o.integration)",
            (uuid4(), kind, now, now, hour, resolution, org, case),
        )

    def lease(self, org: UUID, now: datetime, until: datetime) -> Lease | None:
        key = uuid4()
        row = self.conn.execute(
            """
            WITH candidate AS (
                SELECT d.id FROM dispatch d WHERE d.org=%s AND d.ready_at<=%s AND d.delivered_at IS NULL AND NOT d.dead
                  AND (d.lease_until IS NULL OR d.lease_until<=%s)
                  AND NOT EXISTS(SELECT 1 FROM dispatch x WHERE (x.org,x.case_id)=(d.org,d.case_id)
                    AND x.version<d.version AND x.delivered_at IS NULL)
                ORDER BY d.ready_at,d.id FOR UPDATE SKIP LOCKED LIMIT 1
            )
            UPDATE dispatch d SET lease_key=%s,lease_until=%s,attempts=d.attempts+1
            FROM candidate k,cases c WHERE d.org=%s AND d.id=k.id AND (c.org,c.id)=(d.org,d.case_id)
            RETURNING d.id,d.version,d.kind,d.occurred_at,c.reference,c.line,d.hour_utc,d.resolution,d.attempts
        """,
            (org, now, now, key, until, org),
        ).fetchone()
        return Lease(key, TicketEvent(*row[:-1]), row[-1]) if row else None

    def finish_job(
        self, org: UUID, job: Lease, when: datetime, failure: str | None, dead: bool
    ) -> bool:
        return (
            self.conn.execute(
                "UPDATE dispatch SET delivered_at=%s,failure=%s,dead=%s,ready_at=%s,lease_key=NULL,lease_until=NULL "
                "WHERE org=%s AND id=%s AND lease_key=%s AND delivered_at IS NULL",
                (None if failure else when, failure, dead, when, org, job.event.id, job.key),
            ).rowcount
            == 1
        )

    def dispatched(self, org: UUID, since: datetime) -> list[tuple[UUID, int]]:
        return list(
            self.conn.execute(
                "SELECT id,version FROM dispatch WHERE org=%s AND delivered_at>=%s ORDER BY delivered_at,id",
                (org, since),
            )
        )

    def resubmit(self, org: UUID, event_id: UUID, now: datetime, dead: bool) -> bool:
        return (
            self.conn.execute(
                "UPDATE dispatch SET dead=false,attempts=0,delivered_at=NULL,ready_at=%s,failure=NULL "
                "WHERE org=%s AND id=%s AND lease_key IS NULL AND ((%s AND dead) OR (NOT %s AND delivered_at IS NOT NULL))",
                (now, org, event_id, dead, dead),
            ).rowcount
            == 1
        )

    def queue_status(self, org: UUID) -> dict[str, Any]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            counts = cursor.execute(
                "SELECT count(*) FILTER(WHERE delivered_at IS NULL) AS pending,"
                "count(*) FILTER(WHERE dead) AS failed,min(occurred_at) FILTER(WHERE delivered_at IS NULL) AS oldest,"
                "max(delivered_at) AS latest FROM dispatch WHERE org=%s",
                (org,),
            ).fetchone()
            failed = cursor.execute(
                "SELECT id,kind,attempts,failure FROM dispatch WHERE org=%s AND dead ORDER BY ready_at LIMIT 20",
                (org,),
            ).fetchall()
        return {**(counts or {}), "failures": failed}

    def refresh_health(self) -> None:
        pending, failed = 0, 0
        oldest = None
        context = self.conn.execute("SELECT current_setting('netdoctor.org',true)").fetchone()
        enabled = self.conn.execute("SELECT id FROM organizations WHERE enabled ORDER BY id")
        for (org,) in enabled:
            self.conn.execute("SELECT set_config('netdoctor.org',%s,true)", (str(org),))
            counts = self.conn.execute(
                "SELECT count(*),count(*) FILTER(WHERE dead),min(occurred_at) "
                "FROM dispatch WHERE org=%s AND delivered_at IS NULL",
                (org,),
            ).fetchone()
            if counts:
                pending += counts[0]
                failed += counts[1]
                if counts[2] is not None and (oldest is None or counts[2] < oldest):
                    oldest = counts[2]
        self.conn.execute(
            "SELECT set_config('netdoctor.org',%s,true)",
            (context[0] if context and context[0] else "",),
        )
        self.conn.execute(
            "INSERT INTO delivery_health(checked_at,pending,failed,oldest) "
            "VALUES(clock_timestamp(),%s,%s,%s) ON CONFLICT(singleton) DO UPDATE SET "
            "checked_at=excluded.checked_at,pending=excluded.pending,failed=excluded.failed,oldest=excluded.oldest",
            (pending, failed, oldest),
        )

    def delivery_health(self) -> dict[str, float]:
        row = self.conn.execute(
            "SELECT extract(epoch FROM checked_at),pending,failed,"
            "greatest(0,extract(epoch FROM clock_timestamp()-oldest)) FROM delivery_health WHERE singleton"
        ).fetchone()
        at, pending, failed, age = row or (0, 0, 0, 0)
        return {
            "worker_last_success_seconds": float(at),
            "queue_pending": float(pending),
            "queue_failed": float(failed),
            "queue_oldest_seconds": float(age),
        }
