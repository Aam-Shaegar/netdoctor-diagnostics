import argparse
import hashlib
from pathlib import Path
from typing import Annotated, Literal, Self
from uuid import UUID

import psycopg
from pydantic import UUID4, Field, model_validator

from common.files import secret

from .database import configured_dsn
from .lifecycle import locked
from .repository import Queries
from .schemas import Body, Cause

Group = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{2,64}$")]


class Reviewed(Body):
    outcome: UUID4
    home: Group
    event: Group
    router: Group
    split: Literal["train", "calibration", "test"]
    cause: Cause
    advice_boundary_checked: bool = Field(strict=True)
    paired_before_repair: bool = Field(strict=True)


class Plan(Body):
    version: Literal["review.v1"]
    batch: UUID4
    organization: Group
    study: Group
    basis: Group
    rows: list[Reviewed] = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def valid(self) -> Self:
        if len({item.outcome for item in self.rows}) != len(self.rows):
            raise ValueError("Повтор итога в плане")
        if not all(item.advice_boundary_checked for item in self.rows):
            raise ValueError("Не проверена граница первого совета")
        return self

    def digest(self) -> bytes:
        return hashlib.sha256(self.model_dump_json().encode()).digest()


def approve(dsn: str, plan: Plan, login: str, hours: int) -> None:
    if hours not in range(1, 25):
        raise ValueError("Предел разрешения от одного до 24 часов")
    with locked(dsn, plan.organization) as (conn, org, enabled):
        person = conn.execute(
            "SELECT oid FROM pg_roles WHERE rolname=%s AND rolcanlogin AND NOT "
            "(rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls) "
            "AND pg_has_role(oid,'nd_review','MEMBER') AND NOT pg_has_role(oid,'nd_api','MEMBER') "
            "AND NOT pg_has_role(oid,'nd_delivery','MEMBER')",
            (login,),
        ).fetchone()
        if not enabled or not person:
            raise ValueError("Требуется активная организация и выделенный читатель")
        ids = [row.outcome for row in plan.rows]
        count = conn.execute(
            "SELECT count(*) FROM label_evidence WHERE org=%s AND id=ANY(%s) AND expires_at>clock_timestamp()",
            (org, ids),
        ).fetchone()
        if not count or count[0] != len(ids):
            raise ValueError("Пропущен исход или отозван допуск")
        conn.execute(
            "INSERT INTO review_permits(id,org,reviewer,reviewer_id,digest,outcomes,expires_at) "
            "VALUES(%s,%s,%s,%s,%s,%s,now()+make_interval(hours=>%s))",
            (plan.batch, org, login, person[0], plan.digest(), ids, hours),
        )
        Queries(conn).audit(org, None, "review.approved", plan.batch)


def cancel(dsn: str, slug: str, batch: UUID) -> None:
    with locked(dsn, slug) as (conn, org, _):
        result = conn.execute(
            "DELETE FROM review_permits WHERE id=%s AND org=%s AND used_at IS NULL", (batch, org)
        )
        if not result.rowcount:
            raise ValueError("Нет ожидающего разрешения. Проверьте уже переданные наборы")
        Queries(conn).audit(org, None, "review.cancelled", batch)


def main() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    assign = commands.add_parser("approve")
    assign.add_argument("--plan", type=Path, required=True)
    assign.add_argument("--login", required=True)
    assign.add_argument("--hours", type=int, default=1)
    revoke = commands.add_parser("cancel")
    revoke.add_argument("--org", required=True)
    revoke.add_argument("--batch", type=UUID, required=True)
    args = parser.parse_args()
    try:
        if args.action == "approve":
            plan = Plan.model_validate_json(secret(args.plan))
            approve(configured_dsn(), plan, args.login, args.hours)
            print("Разрешена однократная выдача. Число исходов", len(plan.rows))
        else:
            cancel(configured_dsn(), args.org, args.batch)
            print("Разрешение отменено")
    except (ValueError, psycopg.Error, OSError):
        raise SystemExit("Проверьте права, план, согласия и срок разрешения") from None


if __name__ == "__main__":
    main()
