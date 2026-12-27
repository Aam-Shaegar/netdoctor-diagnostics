import json
import os
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg

from common.environment import managed
from common.files import private, secret
from deploy.provision import ROOT, setup
from server.adapters import Vault, fingerprint
from server.domain import Actor, Case, Grant, Outcome, Role, StoredReport
from server.repository import Queries
from server.schemas import OutcomeRequest, Summary
from server.service.observations import observe
from server.transport.company import Profile


def example(moment: datetime, *, node: bool) -> Summary:
    content = json.loads(Path(__file__).with_name("episode.json").read_bytes())
    content.update(session=str(uuid4()), hour_utc=int(moment.timestamp()) // 3600)
    if node:
        original, cable = content["intervals"]
        cable.update(
            start_ms=0,
            change="start",
            alpha=original["alpha"],
            deviation_ms=78000,
            marks_ms=[85000],
        )
        content.update(
            intervals=[cable],
            refined=None,
            first={
                "cause": None,
                "action": "observe",
                "confidence": None,
                "model": None,
                "evidence": "one_slow",
            },
        )
    return Summary.model_validate(content)


def report(tx: Queries, vault: Vault, case: Case, *, node: bool) -> None:
    now = case.opened_at
    grant = Grant(uuid4(), case.org, case.id, now + timedelta(minutes=5), 0, False, 14)
    if not tx.issue(grant, secrets.token_bytes(32), secrets.token_hex(32)):
        raise RuntimeError("Не удалось создать учебное разрешение")
    record = example(now, node=node)
    data = record.model_dump(mode="json", by_alias=True)
    receipt = tx.store_report(
        StoredReport(
            grant,
            uuid4(),
            fingerprint(data),
            record.session,
            secrets.token_bytes(32),
            now,
            now + timedelta(days=14),
            vault.seal(data),
            False,
        )
    )
    tx.record_service(grant, receipt, observe(data), now, "0.2.0")


def setup_examples(conn: psycopg.Connection, vault: Vault) -> str:
    if managed() or os.getenv("ND_PREVIEW") != "synthetic":
        raise RuntimeError("Примеры разрешены только на отдельном локальном стенде")
    rows = conn.execute("SELECT id,slug FROM organizations FOR UPDATE").fetchall()
    if len(rows) != 1 or rows[0][1] != "lab":
        raise RuntimeError("Не найдена учебная организация")
    org = rows[0][0]
    if conn.execute(
        "SELECT 1 FROM audit_events WHERE org=%s AND kind='preview.created'", (org,)
    ).fetchone():
        return str(org)
    if conn.execute(
        "SELECT 1 FROM cases UNION ALL SELECT 1 FROM company_profiles LIMIT 1"
    ).fetchone():
        raise RuntimeError("Заполнение допускается только в новой учебной базе")
    tx = Queries(conn)
    agent = conn.execute(
        "SELECT id FROM staff WHERE org=%s AND login='agent' AND role='agent'", (org,)
    ).fetchone()
    if not agent:
        raise RuntimeError("Нужен оператор стенда")
    actor = Actor(org, agent[0], Role.AGENT, uuid4(), None)
    profile = Profile(
        format="profile.v1",
        name="Пробная сеть",
        initials="ПС",
        palette="teal",
        greeting="Проверьте соединение и сравните два замера. Для учебного обращения используйте вымышленный номер.",
        phone="",
        hours="Учебный пример",
        support_url="",
    )
    if not tx.save_profile(org, 0, profile.model_dump()):
        raise RuntimeError("Профиль учебного стенда уже занят")
    conn.execute(
        "UPDATE organizations SET minute_minor=350,visit_minor=5000,monthly_cap=75,line_minor=125,setup_minor=1000,require_otp=true WHERE id=%s",
        (org,),
    )
    now = datetime.now(UTC)
    first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    history = max(first, now - timedelta(days=8))
    for i, minutes in enumerate([14, 9, 13, 15, 9, 12, 0, 0]):
        name = f"DEMO-{301 + i}" if minutes else ("DEMO-401" if i == 6 else "DEMO-402")
        arm = "assisted" if i < 3 else "usual" if i < 6 else "standard"
        line = f"sample-{i + 1}"
        if minutes:
            conn.execute(
                "INSERT INTO pilot_assignments(org,line,arm) VALUES(%s,%s,%s)", (org, line, arm)
            )
        moment = history if minutes else max(first, now - timedelta(minutes=i))
        case = tx.create_case(actor, name, line, arm, moment)
        if not case:
            raise RuntimeError("Повтор учебного обращения")
        if i < 3 or i == 6:
            report(tx, vault, case, node=i < 3)
        if minutes:
            item = OutcomeRequest(
                version=1,
                decision="close",
                line_result="normal",
                minutes=minutes,
                visit=i in (2, 4),
                install_minor=150 if i < 3 else 0,
                infrastructure_minor=10,
            )
            cost = (
                minutes * 350
                + int(item.visit) * 5000
                + item.infrastructure_minor
                + item.install_minor
            )
            if not tx.save_event(
                case,
                Outcome(**item.model_dump()),
                "closed",
                False,
                cost,
                min(now, moment + timedelta(minutes=minutes)),
            ):
                raise RuntimeError("Учебное обращение осталось открытым")
    tx.audit(org, None, "preview.created", org)
    return str(org)


def main() -> None:
    if managed() or os.getenv("ND_PREVIEW") != "synthetic":
        raise RuntimeError("Ожидался отдельный локальный стенд")
    dsn = setup()
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        uid = setup_examples(conn, Vault(secret(ROOT / "vault")))
        card = Path("/private/installation")
        if card.exists():
            if secret(card).decode() != uid:
                raise RuntimeError("Идентификатор демонстрации изменился")
        else:
            private(card, uid.encode())
    print("Учебная организация и примеры готовы")


if __name__ == "__main__":
    main()
