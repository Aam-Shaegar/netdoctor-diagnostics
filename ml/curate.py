import argparse
import hashlib
import hmac
import json
import os
import time
from datetime import datetime
from pathlib import Path
from uuid import UUID

import psycopg
from cryptography.fernet import InvalidToken

from common.files import private, protected, secret
from server.adapters import Vault
from server.database import configured_dsn
from server.review import Plan, Reviewed
from server.schemas import Summary

from .data import Row, features, read_partner, validate, validate_partner

RESOLUTIONS = {
    "device_updated": "device",
    "router_moved": "wireless",
    "load_stopped": "load",
    "line_repaired": "beyond",
    "dns_restored": "dns",
    "service_restored": "external",
}


def project(
    item: Reviewed,
    plan: Plan,
    digest: bytes,
    key: bytes,
    vault: Vault,
    tenant: UUID,
    line: str,
    resolution: str,
    received: datetime,
    until: datetime,
    ciphertext: bytes,
) -> Row:
    def group(kind: str, data: str) -> str:
        value = f"{plan.study}\0{kind}\0{data}".encode()
        return hmac.digest(key, value, "sha256").hex()

    if len(key) != 32 or item.cause != RESOLUTIONS.get(resolution):
        raise ValueError("Проверьте ключ группы и сверку исхода")
    report = Summary.model_validate(vault.open(ciphertext))
    if report.hour_utc > int(received.timestamp()) // 3600:
        raise ValueError("Время измерения находится в будущем")
    first = report.intervals[0].model_dump(mode="json", exclude_unset=True)
    after = None
    if item.paired_before_repair:
        if len(report.intervals) != 2 or report.intervals[1].change not in {
            "cable",
            "near",
            "retest",
        }:
            raise ValueError("Нет проверенного окна сравнения до ремонта")
        after = report.intervals[1].model_dump(mode="json", exclude_unset=True)
        features(first, after)
    features(first)
    row = {
        "origin": "partner",
        "study": group("study", plan.study),
        "basis": group("basis", plan.basis),
        "review_sha256": digest.hex(),
        "valid_until": int(until.timestamp()),
        "sample": group("outcome", str(item.outcome)),
        "split": item.split,
        "line": group("line", f"{tenant}/{line}"),
        "home": group("home", item.home),
        "event": group("event", item.event),
        "period": report.hour_utc,
        "operator": group("operator", str(tenant)),
        "router": group("router", item.router),
        "allowed": True,
        "confirmed": True,
        "cause": item.cause,
        "first": first,
        "after": after,
    }
    validate_partner(row, int(time.time()))
    return row


def extract(conn: psycopg.Connection, plan: Plan, key: bytes, vault: Vault) -> list[Row]:
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout='3s'")
        conn.execute("SET LOCAL statement_timeout='15s'")
        digest = plan.digest()
        results = conn.execute("SELECT * FROM take_review(%s,%s)", (plan.batch, digest)).fetchall()
        index = {item.outcome: item for item in plan.rows}
        if len(results) != len(index) or {row[0] for row in results} != set(index):
            raise ValueError("Нет актуального допуска ко всем исходам")
        return [
            project(index[outcome], plan, digest, key, vault, *values)
            for outcome, *values in results
        ]


def write(rows: list[Row], path: Path) -> None:
    if path.suffix != ".jsonl":
        raise ValueError("Нужен файл JSONL вне репозитория")
    private(
        path,
        b"".join(json.dumps(row, sort_keys=True, allow_nan=False).encode() + b"\n" for row in rows),
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    tasks = parser.add_subparsers(dest="action", required=True)
    single = tasks.add_parser("extract")
    single.add_argument("--plan", type=Path, required=True)
    single.add_argument("--study-key", type=Path, required=True)
    single.add_argument("--out", type=Path, required=True)
    merge = tasks.add_parser("combine")
    merge.add_argument("sources", nargs="+", type=Path)
    merge.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.out.exists() or args.out.suffix != ".jsonl":
            raise ValueError("Нужен новый файл")
        if args.action == "extract":
            plan = Plan.model_validate_json(secret(args.plan))
            vault = Vault(secret(Path(os.environ["ND_VAULT_FILE"])))
            key = protected(args.study_key, 32)
            with psycopg.connect(configured_dsn(), connect_timeout=4) as conn:
                rows = extract(conn, plan, key, vault)
        else:
            rows = [row for path in args.sources for row in read_partner(path)]
            validate(rows)
        write(rows, args.out)
        print("Подготовлено подтверждённых эпизодов", len(rows))
        print("SHA-256", hashlib.sha256(args.out.read_bytes()).hexdigest())
    except (ValueError, TypeError, KeyError, psycopg.Error, OSError, InvalidToken):
        raise SystemExit(
            "Выгрузка не состоялась. Проверьте согласия, срок, разбиение, права и файлы"
        ) from None


if __name__ == "__main__":
    main()
