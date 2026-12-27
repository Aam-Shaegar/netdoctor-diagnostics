import json
import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from common.files import private, protected
from ml.curate import extract, write
from ml.data import dataset, features, validate
from ml.train import data_digest
from server.lifecycle import access
from server.review import Plan, approve, cancel
from tests.test_accounting import apply, impair, pair

pytestmark = pytest.mark.anyio


@pytest.fixture
def reviewers(database):
    if not os.getenv("ND_TEST_GROUPS"):
        pytest.skip("Роли БД проверяются в tests.postgres")
    users = ["nd_review_" + uuid4().hex for _ in range(2)]
    with psycopg.connect(database, autocommit=True) as db:
        try:
            for role in users:
                db.execute(
                    sql.SQL("CREATE ROLE {} LOGIN IN ROLE nd_review").format(sql.Identifier(role))
                )
            yield users
        finally:
            for role in users:
                db.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))


@contextmanager
def as_reader(api, login):
    with psycopg.connect(api.dsn, autocommit=True) as conn:
        conn.execute(sql.SQL("SET SESSION AUTHORIZATION {}").format(sql.Identifier(login)))
        assert conn.execute("SELECT session_user").fetchone()[0] == login
        yield conn


def request(outcome, **values):
    return Plan.model_validate(
        {
            "version": "review.v1",
            "batch": uuid4(),
            "organization": "north",
            "study": "cycle1",
            "basis": "purpose9",
            "rows": [
                {
                    "outcome": outcome,
                    "home": "house37",
                    "event": "event7",
                    "split": "train",
                    "router": "family5",
                    "cause": "beyond",
                    "advice_boundary_checked": True,
                    "paired_before_repair": False,
                    **values,
                }
            ],
        }
    )


async def close(api, org="north", allowed=True):
    agent = await api.login(org=org)
    case = await api.case(agent, uuid4().hex)
    initial, fields = await pair(api, agent, case, allowed)
    result = (await apply(api, agent, case, **fields)).raise_for_status().json()
    assert result["verified"] and result["label_allowed"] is allowed
    return request(result["id"]), initial, fields


async def test_double_permission_one_time_claim_and_non_owner(api, reviewers, tmp_path):
    reader, other = reviewers
    plan, original, proof = await close(api)
    key = secrets.token_bytes(32)
    assert Plan.model_validate_json(plan.model_dump_json()).digest() == plan.digest()
    approve(api.dsn, plan, reader, 2)
    with as_reader(api, other) as conn, pytest.raises(ValueError):
        extract(conn, plan, key, api.vault)
    with as_reader(api, reader) as conn:
        for table in (
            "report_bodies",
            "label_evidence",
            "review_permits",
            "receipts",
            "organizations",
            "cases",
            "staff",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql.SQL("SELECT * FROM {}").format(sql.Identifier(table)))
        edited = plan.model_copy(deep=True)
        edited.rows[0].split = "test"
        with pytest.raises(ValueError):
            extract(conn, edited, key, api.vault)
        with pytest.raises(ValueError):
            extract(conn, plan, b"short", api.vault)
        rows = extract(conn, plan, key, api.vault)
        with pytest.raises(ValueError):
            extract(conn, plan, key, api.vault)
    assert len(rows) == 1 and rows[0]["after"] is None
    row = rows[0]
    assert row["first"]["alpha"]["missed"] == 1 and row["cause"] == "beyond"
    assert row["period"] == original["summary"]["hour_utc"]
    assert row["review_sha256"] == plan.digest().hex()
    assert len(api.query("SELECT seq FROM audit_events WHERE kind='review.claimed'")) == 1
    assert features(row["first"]) == features(original["summary"]["intervals"][0])
    path = tmp_path / "approved.jsonl"
    write(rows, path)
    for value in (
        str(plan.batch),
        str(plan.rows[0].outcome),
        original["summary"]["session"],
        proof["after_id"],
        "house37",
        "purpose9",
        "line_repaired",
        "credential",
        "confidence",
        "symptom",
        "reference",
    ):
        assert value not in path.read_text()
    with pytest.raises(FileExistsError):
        write(rows, path)
    with pytest.raises(ValueError):
        cancel(api.dsn, "north", plan.batch)
    with pytest.raises(psycopg.errors.InsufficientPrivilege), psycopg.connect(api.dsn) as db:
        db.execute("SET LOCAL ROLE nd_api")
        db.execute("SELECT * FROM take_review(%s,%s)", (plan.batch, plan.digest()))


async def test_recheck_organization_consent_expiry_approval_and_labels(api, reviewers):
    login = reviewers[0]
    key = secrets.token_bytes(32)
    plan, original, proof = await close(api)
    south, *_ = await close(api, org="south")
    no, *_ = await close(api, allowed=False)
    for invalid in (south, no):
        with pytest.raises(ValueError):
            approve(api.dsn, invalid, login, 1)
    with pytest.raises(ValueError):
        approve(api.dsn, plan, login, 25)
    with pytest.raises(ValueError):
        request(plan.rows[0].outcome, advice_boundary_checked=False)
    for details in ({"cause": "device"}, {"paired_before_repair": True}):
        wrong = request(plan.rows[0].outcome, **details)
        approve(api.dsn, wrong, login, 1)
        with as_reader(api, login) as reader, pytest.raises(ValueError):
            extract(reader, wrong, key, api.vault)
    for cause in ("cancel", "suspend", "expired", "revoke"):
        current = request(plan.rows[0].outcome)
        approve(api.dsn, current, login, 1)
        if cause == "cancel":
            cancel(api.dsn, "north", current.batch)
        elif cause == "suspend":
            access(api.dsn, "north", "suspend")
            access(api.dsn, "north", "resume")
        elif cause == "expired":
            with psycopg.connect(api.dsn) as owner:
                owner.execute(
                    "UPDATE review_permits SET issued_at=now()-interval '2 hours',expires_at=now()-interval '1 hour' WHERE id=%s",
                    (current.batch,),
                )
        else:
            revoke = await api.http.post(
                "reports/" + proof["before_id"] + "/revoke",
                headers={"Authorization": "Bearer " + original["revoke_key"]},
            )
            assert revoke.status_code == 204
        with as_reader(api, login) as reader, pytest.raises(ValueError):
            extract(reader, current, key, api.vault)
    assert not api.query("SELECT seq FROM audit_events WHERE kind='review.claimed'")


async def test_comparison_uses_only_pre_repair_intervals(api, reviewers):
    agent = await api.login()
    case = await api.case(agent)
    first = await api.report(agent, case, True)
    impair(first)
    baseline = first["summary"]["intervals"][0]
    compared = deepcopy(baseline)
    compared.update(start_ms=12000, marks_ms=[], change="retest")
    compared["alpha"]["p95_ms"] = 350
    first["summary"]["intervals"].append(compared)
    first["summary"]["refined"] = first["summary"]["first"]
    before = (await api.send(first)).raise_for_status().json()["id"]
    api.now += timedelta(seconds=30)
    repaired = await api.report(agent, case, True)
    after = (await api.send(repaired)).raise_for_status().json()["id"]
    result = (
        (
            await apply(
                api,
                agent,
                case,
                before_id=before,
                after_id=after,
                evidence="engineer",
                customer_confirmed=True,
                resolution="line_repaired",
            )
        )
        .raise_for_status()
        .json()
    )
    plan = request(result["id"], paired_before_repair=True)
    approve(api.dsn, plan, reviewers[0], 1)
    with as_reader(api, reviewers[0]) as reader:
        row = extract(reader, plan, secrets.token_bytes(32), api.vault)[0]
    assert row["after"]["alpha"]["p95_ms"] == 350
    assert row["after"] != repaired["summary"]["intervals"][0]


async def test_parallel_claim_has_one_recipient(api, reviewers):
    plan, *_ = await close(api)
    login = reviewers[0]
    approve(api.dsn, plan, login, 1)
    key = secrets.token_bytes(32)

    def take():
        try:
            with as_reader(api, login) as reader:
                return len(extract(reader, plan, key, api.vault))
        except ValueError:
            return 0

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(take) for _ in range(2)]
        assert sorted(job.result() for job in attempts) == [0, 1]


async def test_private_export_input_boundaries(api, reviewers, tmp_path):
    plan, *_ = await close(api)
    approve(api.dsn, plan, reviewers[0], 1)
    with as_reader(api, reviewers[0]) as reader:
        row = extract(reader, plan, secrets.token_bytes(32), api.vault)[0]
    rows = [
        dict(
            row,
            **{
                key: secrets.token_hex(32)
                for key in ("line", "home", "event", "operator", "router", "sample")
            },
            period=i,
            split=split,
        )
        for i, split in enumerate(("train", "calibration", "test"))
    ]
    validate(rows)
    renewed = [
        dict(row, valid_until=row["valid_until"] + 1, review_sha256=secrets.token_hex(32))
        for row in rows
    ]
    assert data_digest(renewed) == data_digest(rows)
    assert data_digest([dict(rows[0], cause="device"), *rows[1:]]) != data_digest(rows)
    unknown = dict(rows[0], cause="unknown", confirmed=False)
    path = tmp_path / "sample.jsonl"
    write([*rows, dict(row, allowed=False), unknown], path)
    assert dataset(path, 3188) == rows
    if os.name != "nt":
        path.chmod(0o644)
        with pytest.raises(ValueError):
            dataset(path, 3188)
    for field, value in (
        ("valid_until", 0),
        ("study", secrets.token_hex(32)),
        ("home", ""),
        ("period", True),
        ("sample", rows[0]["sample"]),
        ("first", {**row["first"], "future_label": "irrelevant"}),
    ):
        modified = deepcopy(rows)
        modified[-1][field] = value
        with pytest.raises(ValueError):
            validate(modified)
    key = tmp_path / "raw"
    data = b" " + secrets.token_bytes(30) + b"\n"
    private(key, data)
    assert protected(key, 32) == data
    assert len(json.loads(plan.model_dump_json())["rows"]) == 1
