from datetime import date, timedelta
from typing import Any
from uuid import UUID

from ..domain import Case, Outcome, Rejected, Role, charge
from ..ports import Transaction
from . import Service
from .observations import quality


def fraction(part: int, total: int) -> float | None:
    return part / total if total else None


class AccountingService:
    def __init__(self, service: Service):
        self.core = service

    def unit(self, token: str) -> dict[str, Any]:
        with self.core.authorized(token) as (tx, actor):
            if actor.role not in (Role.ADMIN, Role.AGENT, Role.SUPERVISOR):
                raise Rejected(403, "role_denied")
            return {"unit": tx.unit(actor.org)}

    def choose_unit(self, token: str, code: str, digits: int, revision: int) -> dict[str, Any]:
        with self.core.authorized(token, Role.ADMIN, step=True) as (tx, actor):
            added = tx.choose_unit(actor.org, code, digits, revision)
            if added is None:
                raise Rejected(409, "stale_policy")
            if added:
                tx.audit(actor.org, actor.user, "accounting.unit", actor.org)
            row = tx.unit(actor.org)
            if not row or (row["code"], row["digits"]) != (code, digits):
                raise Rejected(409, "accounting_unit_fixed")
            return {"unit": row}

    def proof(self, tx: Transaction, case: Case, value: Outcome) -> tuple[bool, bool]:
        if not value.before_id and not value.after_id:
            return False, False
        if not value.before_id or not value.after_id or value.before_id == value.after_id:
            raise Rejected(422, "two_reports_required")
        rows = tx.evidence(case, self.core.now(), value.before_id, value.after_id)
        if len(rows) != 2:
            raise Rejected(404, "evidence_unavailable")
        before, after = rows
        if (
            before["id"] != value.before_id
            or after["received_at"] <= before["received_at"]
            or before["session_id"] == after["session_id"]
        ):
            raise Rejected(422, "retest_order")
        initial = self.core.vault.open(before["ciphertext"])
        repeated = self.core.vault.open(after["ciphertext"])
        window = repeated["intervals"][-1]
        baseline = initial["intervals"][0]
        comparable = (
            initial["hour_utc"] <= repeated["hour_utc"]
            and initial["symptom"] == repeated["symptom"]
            and baseline["vpn"] == window["vpn"]
        )
        measured = all(baseline[k]["attempts"] >= 5 for k in ("alpha", "beta"))
        recovered = (
            all(quality(window, k) == "normal" for k in ("alpha", "beta"))
            and window["dns"]["attempts"] >= 5
            and window["dns"]["missed"] == 0
        )
        degraded = any(
            (baseline[node]["loss"] or 0) >= 0.05 or (baseline[node]["p95_ms"] or 0) > 250
            for node in ("gateway", "alpha", "beta", "dns")
        )
        if value.resolution == "line_repaired":
            degraded = value.line_result == "fault" and all(
                quality(baseline, k) == "impaired" for k in ("alpha", "beta")
            )
        verified = bool(
            degraded
            and value.decision == "close"
            and value.resolution != "unknown"
            and value.evidence == "engineer"
            and value.customer_confirmed
            and measured
            and comparable
            and recovered
        )
        return verified, bool(verified and before["training"] and after["training"])

    def outcome(self, token: str, case_id: UUID, value: Outcome) -> dict[str, Any]:
        with self.core.authorized(token, Role.AGENT) as (tx, actor):
            case = self.core.owned(tx, actor, case_id, write=True)
            if value.version != case.version:
                raise Rejected(409, "stale_case")
            if value.decision != "close" and (
                value.resolution != "unknown"
                or value.customer_confirmed
                or value.before_id
                or value.after_id
            ):
                raise Rejected(422, "close_required")
            if value.decision == "escalate" and case.status == "escalated":
                raise Rejected(409, "already_escalated")
            verified, eligible = self.proof(tx, case, value)
            status = {
                "escalate": "escalated",
                "close": "closed",
                "cancel": "cancelled",
                "note": case.status,
            }[value.decision]
            minute, visit = tx.charge_rates(actor.org)
            cost = (
                value.minutes * minute
                + int(value.visit) * visit
                + value.infrastructure_minor
                + value.install_minor
            )
            now = self.core.now()
            event = tx.save_event(case, value, status, verified, cost, now)
            if not event:
                raise Rejected(409, "stale_case")
            if status == "cancelled":
                tx.cancel_service(case, now)
            tx.publish(
                actor.org,
                case.id,
                value.decision,
                now,
                resolution=value.resolution if verified else None,
            )
            tx.audit(actor.org, actor.user, "case." + value.decision, event)
            return {
                "id": event,
                "version": case.version + 1,
                "status": status,
                "verified": verified,
                "label_allowed": eligible,
            }

    def quality(self, token: str, period: date) -> dict[str, Any]:
        if period.day != 1 or period == date(9999, 12, 1):
            raise Rejected(422, "month_start_required")
        until = (period + timedelta(days=32)).replace(day=1)
        with self.core.authorized(token, Role.SUPERVISOR) as (tx, actor):
            now = self.core.now()
            invoice, stats = tx.monthly(actor.org, period, until, now)
            bill = charge(invoice)
            for row in stats:
                row["infrastructure_minor_exact"] = str(row.pop("infrastructure_minor"))
                row["install_minor_exact"] = str(row.pop("install_minor"))
                row["cost_per_solved"] = fraction(row["cost_minor"], row["solved"])
                row["repeat_rate"] = fraction(row["repeats"], row["mature"])
                row["unknown_rate"] = fraction(row["uncertain"], row["measured"])
                row["confirmed_rate"] = fraction(row["confirmed"], row["solved"])
            by_arm = {r["arm"]: r for r in stats}
            savings = None
            repeats_delta = None
            if {"assisted", "usual"} <= by_arm.keys():
                control = by_arm["usual"]
                assisted = by_arm["assisted"]
                if control["cost_per_solved"] and assisted["cost_per_solved"] is not None:
                    savings = 1 - assisted["cost_per_solved"] / control["cost_per_solved"]
                if control["repeat_rate"] is not None and assisted["repeat_rate"] is not None:
                    repeats_delta = assisted["repeat_rate"] - control["repeat_rate"]
            return {
                "period": period,
                "as_of": now,
                "invoice": bill,
                "groups": stats,
                "savings": savings,
                "repeat_delta": repeats_delta,
            }
