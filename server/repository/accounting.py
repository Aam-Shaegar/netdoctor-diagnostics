from datetime import date, datetime
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from ..domain import Case, Grant, Observation, Outcome, Receipt

INVOICE = sql.SQL("""
    SELECT coalesce(k.cap,o.monthly_cap) AS cap,
        coalesce(k.line_minor,o.line_minor) AS line_minor,
        coalesce(k.setup_minor,0) AS setup_minor, k.period IS NOT NULL AS frozen,
        events.active,events.cancellations,events.services
    FROM organizations o
    LEFT JOIN contracts k ON k.org=o.id AND k.period=%(period)s
    CROSS JOIN LATERAL (
        SELECT count(DISTINCT line) FILTER (WHERE cancelled_at IS NULL) AS active,
            count(*) FILTER (WHERE cancelled_at IS NOT NULL) AS cancellations,
            count(*) FILTER (WHERE cancelled_at IS NULL) AS services
        FROM service_events WHERE org=o.id AND period=%(period)s
    ) events
    WHERE o.id=%(org)s
""")

MONTH = sql.SQL("""
    WITH bill AS ({}),
    stats AS (
        SELECT c.arm,count(*) AS cases,count(*) FILTER (WHERE c.status='closed') AS solved,
            count(*) FILTER (WHERE w.visits>0) AS visits,count(*) FILTER (WHERE w.verified) AS confirmed,
            coalesce(sum(w.amount),0) AS cost_minor,count(d.uncertain) AS measured,
            coalesce(sum(w.minutes),0) AS minutes,coalesce(sum(w.visits),0) AS visit_count,
            coalesce(sum(w.infrastructure),0) AS infrastructure_minor,
            coalesce(sum(w.install),0) AS install_minor,
            count(*) FILTER(WHERE coalesce(w.amount,0)=0) AS zero_cost,
            count(*) FILTER (WHERE d.uncertain) AS uncertain,
            count(*) FILTER (WHERE c.finished_at<=%(now)s - interval '7 days') AS mature,
            count(*) FILTER (WHERE c.finished_at<=%(now)s - interval '7 days' AND EXISTS(
                SELECT 1 FROM cases x WHERE x.org=c.org AND x.line=c.line AND x.id<>c.id
                    AND x.status<>'cancelled' AND x.opened_at>c.finished_at
                    AND x.opened_at<=c.finished_at + interval '7 days'
            )) AS repeats
        FROM cases c
        CROSS JOIN LATERAL (
            SELECT sum(e.total_minor) AS amount,sum(e.minutes) AS minutes,
                count(*) FILTER (WHERE e.visit) AS visits,bool_or(e.verified) AS verified,
                sum(e.infrastructure_minor) AS infrastructure,sum(e.install_minor) AS install
            FROM case_events e WHERE e.org=c.org AND e.case_id=c.id
        ) w
        LEFT JOIN LATERAL (
            SELECT m.uncertain FROM observations m JOIN receipts r ON m.receipt_id=r.id AND m.org=r.org
            WHERE m.org=c.org AND m.case_id=c.id AND r.expires_at>%(now)s
                AND r.revoked_at IS NULL AND r.erased_at IS NULL
            ORDER BY r.received_at,r.id LIMIT 1
        ) d ON true
        WHERE c.org=%(org)s AND c.status<>'cancelled' AND c.opened_at>=%(period)s AND c.opened_at<%(until)s
        GROUP BY c.arm
    )
    SELECT to_jsonb(bill), coalesce((SELECT jsonb_agg(stats ORDER BY arm) FROM stats),'[]'::jsonb) FROM bill
""").format(INVOICE)


class Accounting:
    conn: psycopg.Connection[tuple[Any, ...]]

    def unit(self, org: UUID) -> dict[str, Any] | None:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                "SELECT code,digits,registered_at FROM accounting_units WHERE org=%s", (org,)
            ).fetchone()

    def choose_unit(self, org: UUID, code: str, digits: int, revision: int) -> bool | None:
        inserted = (
            self.conn.execute(
                "INSERT INTO accounting_units(org,code,digits) VALUES (%s,%s,%s) "
                "ON CONFLICT(org) DO NOTHING",
                (org, code, digits),
            ).rowcount
            == 1
        )

        if (
            inserted
            and not self.conn.execute(
                "UPDATE organizations SET revision=revision+1 WHERE id=%s AND revision=%s",
                (org, revision),
            ).rowcount
        ):
            return None
        return inserted

    def assign(self, org: UUID, line: str, proposal: str) -> str:
        row = self.conn.execute("SELECT pilot FROM organizations WHERE id=%s", (org,)).fetchone()
        if not row or not row[0]:
            return "standard"
        arm = self.conn.execute(
            "INSERT INTO pilot_assignments(org,line,arm) VALUES(%s,%s,%s) "
            "ON CONFLICT(org,line) DO UPDATE SET line=excluded.line RETURNING arm",
            (org, line, proposal),
        ).fetchone()
        if not arm:
            raise RuntimeError("Не удалось закрепить вариант пилота")
        return str(arm[0])

    def record_service(
        self, grant: Grant, receipt: Receipt, observed: Observation, now: datetime, client: str
    ) -> None:
        org = grant.org
        period = now.date().replace(day=1)
        self.conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,742))", (str(org),))
        self.conn.execute(
            "INSERT INTO contracts(org,period,cap,line_minor,setup_minor) "
            "SELECT id,%s,monthly_cap,line_minor,CASE WHEN NOT EXISTS(SELECT 1 FROM contracts WHERE org=%s) "
            "THEN setup_minor ELSE 0 END FROM organizations WHERE id=%s ON CONFLICT(org,period) DO NOTHING",
            (period, org, org),
        )
        self.conn.execute(
            "INSERT INTO service_events(org,receipt_id,case_id,period,line,received_at) "
            "SELECT org,%s,id,%s,line,%s FROM cases WHERE org=%s AND id=%s",
            (receipt.id, period, now, org, grant.case),
        )
        self.conn.execute(
            "UPDATE receipts SET client_version=%s WHERE org=%s AND id=%s",
            (client, org, receipt.id),
        )
        self.conn.execute(
            "INSERT INTO observations(org,case_id,receipt_id,hour_utc,uncertain,alpha,beta)"
            " VALUES(%s,%s,%s,%s,%s,%s,%s)",
            (
                org,
                grant.case,
                receipt.id,
                observed.hour,
                observed.uncertain,
                observed.alpha,
                observed.beta,
            ),
        )

    def evidence(
        self, case: Case, now: datetime, before: UUID, after: UUID
    ) -> list[dict[str, Any]]:
        query = (
            "SELECT r.id,r.session_id,r.received_at,b.training,b.ciphertext FROM receipts r JOIN report_bodies b "
            "ON (b.org,b.case_id,b.receipt_id)=(r.org,r.case_id,r.id) "
            "WHERE r.org=%s AND r.case_id=%s AND r.id IN (%s,%s) AND r.expires_at>%s AND "
            "r.revoked_at IS NULL AND r.erased_at IS NULL ORDER BY r.received_at FOR SHARE OF r,b"
        )
        with self.conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(query, (case.org, case.id, before, after, now)).fetchall()

    def charge_rates(self, org: UUID) -> tuple[int, int]:
        row = self.conn.execute(
            "SELECT minute_minor,visit_minor FROM organizations WHERE id=%s", (org,)
        ).fetchone()
        if not row:
            raise RuntimeError("Не удалось получить ставки")
        return int(row[0]), int(row[1])

    def save_event(
        self, case: Case, outcome: Outcome, status: str, verified: bool, cost: int, now: datetime
    ) -> UUID | None:
        changed = self.conn.execute(
            "UPDATE cases SET version=version+1,status=%s,finished_at=%s "
            "WHERE org=%s AND id=%s AND owner_id=%s AND version=%s RETURNING version",
            (
                status,
                now if status in {"closed", "cancelled"} else None,
                case.org,
                case.id,
                case.owner,
                outcome.version,
            ),
        ).fetchone()
        if not changed:
            return None
        event = uuid4()
        self.conn.execute(
            "INSERT INTO case_events(org,case_id,id,version,actor,occurred_at,decision,line_result,"
            "resolution,evidence,before_id,after_id,customer_confirmed,verified,minutes,visit,infrastructure_minor,install_minor,total_minor) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                case.org,
                case.id,
                event,
                changed[0],
                case.owner,
                now,
                outcome.decision,
                outcome.line_result,
                outcome.resolution,
                outcome.evidence,
                outcome.before_id,
                outcome.after_id,
                outcome.customer_confirmed,
                verified,
                outcome.minutes,
                outcome.visit,
                outcome.infrastructure_minor,
                outcome.install_minor,
                cost,
            ),
        )
        return event

    def cancel_service(self, case: Case, now: datetime) -> None:
        self.conn.execute(
            "UPDATE service_events SET cancelled_at=%s WHERE org=%s AND case_id=%s AND cancelled_at IS NULL",
            (now, case.org, case.id),
        )

    def history(self, case: Case) -> list[dict[str, Any]]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                "SELECT version,decision,line_result,resolution,evidence,occurred_at,customer_confirmed,"
                "verified,minutes,visit,before_id,after_id FROM case_events WHERE org=%s AND case_id=%s ORDER BY version DESC",
                (case.org, case.id),
            ).fetchall()

    def invoice(self, org: UUID, period: date) -> dict[str, Any]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(INVOICE, {"period": period, "org": org}).fetchone()
        if not row:
            raise RuntimeError("Не удалось получить расчёт")
        return row

    def monthly(
        self, org: UUID, since: date, until: date, now: datetime
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        row = self.conn.execute(
            MONTH, {"org": org, "period": since, "until": until, "now": now}
        ).fetchone()
        if not row:
            raise RuntimeError("Не удалось получить сводку за месяц")
        return row[0], row[1]
