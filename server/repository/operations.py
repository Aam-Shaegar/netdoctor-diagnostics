from dataclasses import asdict
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..domain import Actor, Case, Policy, StaffChange


class OperationsQueries:
    conn: psycopg.Connection[tuple[Any, ...]]

    def readiness(self, org: UUID) -> dict[str, Any]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                "SELECT o.slug AS organization,o.require_otp,o.revision AS policy_revision, "
                "o.report_days,o.grant_seconds,o.integration,o.allowed_clients, "
                "coalesce(p.revision,0) AS profile_revision, "
                "coalesce((p.profile->>'support_url')<>'' OR (p.profile->>'phone')<>'',false) AS contact, "
                "s.agents,s.supervisors,s.engineers, "
                "EXISTS (SELECT 1 FROM service_events WHERE org=o.id) AS report_received, "
                "EXISTS (SELECT 1 FROM delivery_health WHERE singleton AND "
                "checked_at BETWEEN clock_timestamp()-interval '180 seconds' AND clock_timestamp()) AS worker "
                "FROM organizations o LEFT JOIN LATERAL (SELECT revision,profile FROM company_profiles "
                "WHERE org=o.id ORDER BY revision DESC LIMIT 1) p ON true "
                "CROSS JOIN LATERAL (SELECT count(*) FILTER(WHERE role='agent') AS agents, "
                "count(*) FILTER(WHERE role='supervisor') AS supervisors, "
                "count(*) FILTER(WHERE role='engineer' AND nodes && o.nodes) AS engineers "
                "FROM staff WHERE org=o.id AND enabled) s WHERE o.id=%s AND o.enabled",
                (org,),
            ).fetchone()
        if row is None:
            raise RuntimeError("Не удалось открыть настройки запуска")
        return row

    def lock_configuration(self, org: UUID) -> None:
        if not self.conn.execute(
            "SELECT id FROM organizations WHERE id=%s AND enabled FOR NO KEY UPDATE",
            (org,),
        ).fetchone():
            raise RuntimeError("Настройки организации недоступны")

    def template(self, org: UUID) -> dict[str, Any]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                "SELECT o.id AS installation,o.slug AS organization,o.revision AS policy_revision, "
                "coalesce(p.revision,0) AS profile_revision,p.profile, "
                "CASE WHEN u.org IS NOT NULL THEN jsonb_build_object('code',u.code,'digits',u.digits) END AS unit, "
                "jsonb_build_object('grant_seconds',o.grant_seconds,'report_days',o.report_days, "
                "'monthly_cap',o.monthly_cap,'setup_minor',o.setup_minor,'line_minor',o.line_minor, "
                "'minute_minor',o.minute_minor,'visit_minor',o.visit_minor) AS terms "
                "FROM organizations o LEFT JOIN LATERAL (SELECT revision,profile FROM company_profiles "
                "WHERE org=o.id ORDER BY revision DESC LIMIT 1) p ON true "
                "LEFT JOIN accounting_units u ON u.org=o.id WHERE o.id=%s AND o.enabled",
                (org,),
            ).fetchone()
        if row is None:
            raise RuntimeError("Не удалось прочитать параметры компании")
        return row

    def profiles(self, org: UUID, limit: int = 5) -> list[dict[str, Any]]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                "SELECT revision,profile,changed_at FROM company_profiles "
                "WHERE org=%s ORDER BY revision DESC LIMIT %s",
                (org, limit),
            ).fetchall()

    def save_profile(self, org: UUID, revision: int, profile: dict[str, Any]) -> bool:
        inserted = self.conn.execute(
            "INSERT INTO company_profiles(org,revision,profile) "
            "SELECT %s,%s,%s WHERE (SELECT coalesce(max(revision),0) FROM company_profiles WHERE org=%s)=%s "
            "ON CONFLICT DO NOTHING",
            (org, revision + 1, Jsonb(profile), org, revision),
        )
        if not inserted.rowcount:
            return False
        self.conn.execute(
            "DELETE FROM company_profiles WHERE org=%s AND revision<=%s",
            (org, revision + 1 - 5),
        )
        return True

    def configuration(self, org: UUID) -> dict[str, Any]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                "SELECT slug,revision,report_days,grant_seconds,monthly_cap,pilot,setup_minor,line_minor,"
                "minute_minor,visit_minor,allowed_clients,nodes,integration FROM organizations WHERE id=%s",
                (org,),
            ).fetchone()
        if not row:
            raise RuntimeError("Отсутствуют настройки организации")
        return row

    def change_policy(self, org: UUID, value: Policy) -> bool:
        return (
            self.conn.execute(
                """
            UPDATE organizations SET revision=revision+1,report_days=%(report_days)s,grant_seconds=%(grant_seconds)s,
            monthly_cap=%(monthly_cap)s,pilot=%(pilot)s,setup_minor=%(setup_minor)s,line_minor=%(line_minor)s,
            minute_minor=%(minute_minor)s,visit_minor=%(visit_minor)s,allowed_clients=%(allowed_clients)s,
            nodes=%(nodes)s,integration=%(integration)s WHERE id=%(org)s AND revision=%(revision)s
        """,
                {"org": org, **asdict(value)},
            ).rowcount
            == 1
        )

    def shorten(self, org: UUID, days: int) -> None:
        self.conn.execute(
            "UPDATE receipts SET expires_at=least(expires_at,received_at+(%s * interval '1 day')) WHERE org=%s",
            (days, org),
        )

    def directory(self, org: UUID) -> list[dict[str, Any]]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                "SELECT id,login,role,enabled,nodes,revision FROM staff WHERE org=%s ORDER BY login",
                (org,),
            ).fetchall()

    def change_staff(self, org: UUID, user: UUID, changes: StaffChange, now: datetime) -> bool:
        result = self.conn.execute(
            "UPDATE staff SET role=%s,enabled=%s,nodes=%s,revision=revision+1 WHERE org=%s AND id=%s AND revision=%s",
            (changes.role.value, changes.enabled, changes.nodes, org, user, changes.revision),
        )
        if not result.rowcount:
            return False
        self.conn.execute(
            "UPDATE sessions SET revoked_at=%s WHERE org=%s AND staff_id=%s AND revoked_at IS NULL",
            (now, org, user),
        )
        self.conn.execute("DELETE FROM invitations WHERE org=%s AND issuer=%s", (org, user))
        return True

    def reassign(self, org: UUID, user: UUID, replacement: UUID) -> int | None:
        target = self.conn.execute(
            "SELECT id FROM staff WHERE org=%s AND id=%s AND enabled AND role='agent' FOR SHARE",
            (org, replacement),
        ).fetchone()
        if not target:
            return None
        return self.conn.execute(
            "UPDATE cases SET owner_id=%s,version=version+1 WHERE org=%s AND owner_id=%s AND status IN ('open','escalated')",
            (replacement, org, user),
        ).rowcount

    def nodes(self, actor: Actor) -> list[str]:
        return [
            r[0]
            for r in self.conn.execute(
                "SELECT unnest(s.nodes) FROM staff s JOIN organizations o ON o.id=s.org "
                "WHERE s.org=%s AND s.id=%s INTERSECT SELECT unnest(nodes) FROM organizations WHERE id=%s",
                (actor.org, actor.user, actor.org),
            )
        ]

    def clusters(self, org: UUID, nodes: list[str], now: datetime) -> list[dict[str, Any]]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT n.hour_utc,n.node,count(DISTINCT n.line) AS lines,
                 count(DISTINCT n.line) FILTER(WHERE n.quality='impaired') AS impaired,
                 count(DISTINCT n.line) FILTER(WHERE n.quality='instrument') AS instrument,
                 count(DISTINCT n.line) FILTER(WHERE n.quality='unknown') AS unknown
                FROM node_signals n
                WHERE n.org=%s AND n.node=ANY(%s) AND n.expires_at>%s
                  AND NOT EXISTS(SELECT 1 FROM incidents i WHERE (i.org,i.node,i.hour_utc)=(n.org,n.node,n.hour_utc))
                GROUP BY n.hour_utc,n.node HAVING count(DISTINCT n.line)>=3
                ORDER BY n.hour_utc DESC,n.node LIMIT 200
            """,
                (org, nodes, now),
            ).fetchall()

    def add_incident(self, actor: Actor, node: str, hour: int, now: datetime) -> UUID | None:
        incident = uuid4()
        row = self.conn.execute(
            "INSERT INTO incidents(org,id,node,hour_utc,opened_at,owner_id) VALUES(%s,%s,%s,%s,%s,%s)"
            " ON CONFLICT(org,node,hour_utc) DO NOTHING RETURNING id",
            (actor.org, incident, node, hour, now, actor.user),
        ).fetchone()
        if not row:
            return None
        self.conn.execute(
            "INSERT INTO incident_scope(org,incident_id,receipt_id) "
            "SELECT org,%s,receipt_id FROM node_signals WHERE org=%s AND node=%s AND hour_utc=%s AND expires_at>%s AND quality='impaired'",
            (incident, actor.org, node, hour, now),
        )
        return incident

    def incidents(
        self, org: UUID, nodes: list[str], now: datetime, selected: UUID | None = None
    ) -> list[dict[str, Any]]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT i.id,i.node,i.hour_utc,i.opened_at,i.version,i.restored_at,
                 count(DISTINCT before.line) AS affected,
                 count(DISTINCT before.line) FILTER (WHERE latest.quality='normal') AS recovered
                FROM incidents i
                LEFT JOIN incident_scope j ON (j.org,j.incident_id)=(i.org,i.id)
                LEFT JOIN node_signals before ON (before.org,before.receipt_id,before.node)=(j.org,j.receipt_id,i.node)
                  AND before.expires_at>%s
                LEFT JOIN LATERAL (
                  SELECT n.quality FROM node_signals n
                  WHERE n.org=i.org AND n.node=i.node AND n.line=before.line AND n.received_at>i.opened_at
                    AND n.hour_utc>=i.hour_utc AND n.expires_at>%s
                  ORDER BY n.received_at DESC,n.receipt_id LIMIT 1
                ) latest ON true
                WHERE i.org=%s AND i.node=ANY(%s) AND (%s::uuid IS NULL OR i.id=%s)
                GROUP BY i.org,i.id ORDER BY i.opened_at DESC LIMIT 100
            """,
                (now, now, org, nodes, selected, selected),
            ).fetchall()

    def restore(self, actor: Actor, incident: UUID, version: int, now: datetime) -> bool:
        return (
            self.conn.execute(
                "UPDATE incidents SET version=version+1,restored_at=%s,restored_by=%s "
                "WHERE org=%s AND id=%s AND version=%s AND restored_at IS NULL",
                (now, actor.user, actor.org, incident, version),
            ).rowcount
            == 1
        )

    def linked_incidents(self, case: Case, now: datetime) -> list[dict[str, Any]]:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                "SELECT DISTINCT i.id,i.node,i.hour_utc,i.restored_at FROM incidents i JOIN incident_scope j ON "
                "(i.org,i.id)=(j.org,j.incident_id) JOIN node_signals n ON (j.org,j.receipt_id,i.node)=(n.org,n.receipt_id,n.node) "
                "WHERE i.org=%s AND n.case_id=%s AND n.expires_at>%s",
                (case.org, case.id, now),
            ).fetchall()

    def public_settings(self, org: UUID) -> dict[str, Any] | None:
        with self.conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                "SELECT coalesce(p.revision,0) AS revision,p.profile, "
                "o.report_days,o.grant_seconds,o.allowed_clients "
                "FROM organizations o LEFT JOIN LATERAL ("
                "SELECT revision,profile FROM company_profiles "
                "WHERE org=o.id ORDER BY revision DESC LIMIT 1"
                ") p ON true WHERE o.id=%s AND o.enabled",
                (org,),
            ).fetchone()
