import json
import tempfile
import time
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import httpx
import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from deploy.company.privacy import Scope, reconcile, snapshot
from deploy.localdb import cluster, invoke
from server.app import create
from server.database import Database, migrate
from server.lifecycle import access
from server.partner import PartnerHTTP
from server.service import utc
from server.service.dispatch import Dispatcher
from tests.api_helpers import Harness
from tests.live import issue, serve
from tests.partner_fixture import Receiver

SOURCE = "netdoctor_test"
LOGICAL = "netdoctor_restore_test"
GRANTS = Path(__file__).parents[1] / "deploy/roles.sql"


def connection(env, database=SOURCE, role=None):
    value = make_conninfo(host=env["PGHOST"], port=env["PGPORT"], dbname=database)
    return make_conninfo(value, options=f"-c role={role}") if role else value


def install_groups(dsn):
    with psycopg.connect(dsn) as owner:
        for _ in range(2):
            owner.execute(GRANTS.read_text())


def verify_boundaries(env, organization):
    checks = [
        ("nd_api", "SELECT id FROM cases", 1),
        ("nd_api", "SELECT receipt_id FROM report_bodies", 1),
        ("nd_api", "SELECT receipt_id FROM service_events", 2),
        ("nd_delivery", "SELECT id FROM dispatch", 3),
    ]
    for role, query, expected in checks:
        with psycopg.connect(connection(env, role=role), autocommit=True) as db:
            assert db.execute("SELECT current_user").fetchone()[0] == role
            assert not db.execute(query).fetchall()
            with db.transaction():
                db.execute("SELECT set_config('netdoctor.org',%s,true)", (str(organization),))
                assert len(db.execute(query).fetchall()) == expected
            assert not db.execute(query).fetchall()
            if role == "nd_delivery":
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    db.execute("SELECT ciphertext FROM report_bodies")
            else:
                assert not db.execute(
                    "SELECT has_column_privilege('staff','credential','UPDATE')"
                ).fetchone()[0]
                assert not db.execute(
                    "SELECT has_column_privilege('organizations','enabled','UPDATE')"
                ).fetchone()[0]
            assert not db.execute("SELECT has_table_privilege('audit_events','DELETE')").fetchone()[
                0
            ]


@contextmanager
def portal(env, api, config, database=SOURCE):
    app = create(connection(env, database, "nd_api"), api.key, partners=config)
    with (
        serve(app, 0) as port,
        httpx.Client(
            base_url=f"http://127.0.0.1:{port}/api/v1/", timeout=5, trust_env=False
        ) as http,
    ):
        assert http.get(f"http://127.0.0.1:{port}/health/ready").is_success
        token = http.post("sessions", json=api.credentials()).raise_for_status().json()["token"]
        http.headers["Authorization"] = "Bearer " + token
        yield http


@contextmanager
def worker(env, config):
    db = Database(connection(env, role="nd_delivery"))
    db.start()
    try:
        with db.transaction() as tx:
            assert tx.purge(utc()) == 0
            tx.refresh_health()
        yield Dispatcher(db, PartnerHTTP.load(config))
    finally:
        db.close()


def deliver(http, payload):
    return (
        http.post(
            "reports",
            json=payload,
            headers={"Idempotency-Key": payload["key"], "X-ND-Client": "0.1.0"},
        )
        .raise_for_status()
        .json()
    )


def create_receipts(env, api, config):
    with portal(env, api, config) as http:
        case = (
            http.post("integration/import", json={"reference": "DR-1"})
            .raise_for_status()
            .json()["id"]
        )
        payload = api.payload(issue(http, case))
        assert (
            http.post(
                "reports", json=payload, headers={"Idempotency-Key": payload["key"]}
            ).status_code
            == 422
        )
        assert not api.query("SELECT id FROM receipts")
        receipt = deliver(http, payload)
        withdrawn = api.payload(issue(http, case), True)
        deleted = deliver(http, withdrawn)
        result = http.delete(
            "reports/" + deleted["id"],
            headers={"Authorization": "Bearer " + withdrawn["revoke_key"]},
        )
        assert result.status_code == 204
        assert api.query("SELECT count(*) FROM active_lines") == [(1,)]
        assert api.query("SELECT count(*) FROM report_bodies WHERE training") == [(0,)]
    with worker(env, config) as dispatcher:
        for _ in range(3):
            assert dispatcher.step("north") == "delivered"
        assert dispatcher.step("north") == "idle"
    return case, payload, receipt


def verify(env, api, config, state, database=SOURCE, *, late_erasure=False):
    case, payload, receipt = state
    assert not migrate(connection(env, database))
    if not late_erasure:
        assert access(connection(env, database), "north", "fence")["sessions"] > 0
    with portal(env, api, config, database) as http:
        reports = http.get("cases/" + case).raise_for_status().json()["reports"]
        if late_erasure:
            rejected = http.post(
                "reports",
                json=payload,
                headers={"Idempotency-Key": payload["key"], "X-ND-Client": "0.1.0"},
            )
            assert rejected.status_code == 410 and not reports
        else:
            assert deliver(http, payload) == receipt
            assert len(reports) == 1 and reports[0]["id"] == receipt["id"]
            assert reports[0]["summary"] == payload["summary"]
        other = http.post("sessions", json=api.credentials(org="south")).raise_for_status().json()
        hidden = http.get("cases/" + case, headers={"Authorization": "Bearer " + other["token"]})
        assert hidden.status_code == 404
    with psycopg.connect(connection(env, database)) as db:
        for name, count in (
            ("cases", 1),
            ("receipts", 2),
            ("active_lines", 1),
            ("report_bodies", 0 if late_erasure else 1),
            ("label_evidence", 0),
            ("dispatch", 3),
        ):
            assert db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] == count
        assert db.execute("SELECT count(*) FROM receipts WHERE erased_at IS NOT NULL").fetchone()[
            0
        ] == (2 if late_erasure else 1)


def after_cut(env, api, config, state, rights):
    _, payload, receipt = state
    with portal(env, api, config) as http:
        removed = http.delete(
            "reports/" + receipt["id"], headers={"Authorization": "Bearer " + payload["revoke_key"]}
        )
        assert removed.status_code == 204
    with psycopg.connect(connection(env)) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        ref = Scope(
            db.execute("SELECT id FROM organizations WHERE slug='north'").fetchone()[0],
            "north",
            "staging",
            api.vault,
        )
        digest = snapshot(db, ref, rights)["sha256"]
    return ref, rights, digest


def reapply(env, reference):
    dsn = connection(env)
    assert access(dsn, "north", "suspend")["sessions"] > 0

    def check(apply):
        with psycopg.connect(dsn) as db:
            return reconcile(db, *reference, apply=apply)["changes"]

    plan = check(False)
    assert plan["erase"] == plan["revoke"] == 1 and plan["unresolved"] == 0
    assert check(True) == plan and check(False)["erase"] == 0
    with psycopg.connect(dsn) as db:
        assert db.execute(
            "SELECT enabled,integration FROM organizations WHERE slug='north'"
        ).fetchone() == (False, False)
        assert not db.execute("SELECT receipt_id FROM report_bodies").fetchall()
        assert not db.execute("SELECT receipt_id FROM observations").fetchall()
    access(dsn, "north", "resume")
    with psycopg.connect(dsn) as db:
        db.execute("UPDATE organizations SET integration=true WHERE slug='north'")


def checkpoint(dsn, archive, later):
    with psycopg.connect(dsn, autocommit=True) as db:
        wal = db.execute(
            "SELECT pg_walfile_name(pg_create_restore_point('nd_test_cut'))"
        ).fetchone()[0]
        reference = later()
        db.execute("UPDATE organizations SET enabled=false WHERE slug='north'")
        db.execute("SELECT pg_switch_wal()")
        for _ in range(200):
            if (archive / wal).is_file() and db.execute(
                "SELECT last_archived_wal >= %s FROM pg_stat_archiver", (wal,)
            ).fetchone()[0]:
                return reference
            time.sleep(0.1)
    raise RuntimeError("Не получен сегмент WAL с контрольной точкой")


def recover(root, cold, archive, api, config, target, state, reference):
    started = time.monotonic()
    (cold / "recovery.signal").touch()
    with (cold / "postgresql.auto.conf").open("a") as out:
        out.write(
            f"\nrestore_command = 'cp {archive}/%f %p'\n"
            "recovery_target_name = 'nd_test_cut'\n"
            "recovery_target_action = 'promote'\n"
        )
    with cluster(root / "copy", restore=True) as env:
        with psycopg.connect(connection(env), autocommit=True) as db:
            for _ in range(300):
                if not db.execute("SELECT pg_is_in_recovery()").fetchone()[0]:
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError("Восстановленная база не перешла в режим записи")
            assert db.execute("SELECT enabled FROM organizations WHERE slug='north'").fetchone()[0]
        reapply(env, reference)
        verify(env, api, config, state, late_erasure=True)
        elapsed = time.monotonic() - started
        events = target.events()
        target.missing(events[-1]["id"])
        with worker(env, config) as dispatcher:
            since = utc() - timedelta(days=14)
            assert dispatcher.reconcile("north", since) == {"checked": 3, "missing": 1}
            assert dispatcher.step("north") == "delivered"
            assert dispatcher.step("north") == "idle"
            assert dispatcher.reconcile("north", since) == {"checked": 3, "missing": 0}
            assert events == target.events()
    return {
        "pitr_to_verified_seconds": round(elapsed, 3),
        "including_reconciliation_seconds": round(time.monotonic() - started, 3),
        "events_checked": 3,
        "missing_before": 1,
        "missing_after": 0,
    }


def drill(root):
    primary = root / "primary"
    primary.mkdir(mode=0o700)
    copy = root / "copy"
    copy.mkdir(mode=0o700)
    cold = copy / "data"
    archive = primary / "archive"
    dump = root / "database.dump"
    target = Receiver(root)
    with serve(target.app, 0) as port:
        with cluster(primary, archive=archive) as env:
            dsn = connection(env)
            assert migrate(dsn)
            install_groups(dsn)
            readonly = Database(
                make_conninfo(dsn, options="-c role=nd_api -c default_transaction_read_only=on")
            )
            readonly.start()
            try:
                assert not readonly.ready(), "Кабинет принимает трафик на БД в режиме чтения"
            finally:
                readonly.close()
            api = Harness(dsn, root)
            config = target.configure(dsn, port)
            invoke(env, "pg_basebackup", "-D", cold, "--wal-method=stream", "--checkpoint=fast")
            invoke(env, "pg_verifybackup", cold)
            state = create_receipts(env, api, config)
            verify_boundaries(
                env, api.query("SELECT id FROM organizations WHERE slug='north'")[0][0]
            )
            invoke(env, "pg_dump", "--format=custom", "--file", dump, SOURCE)
            started = time.monotonic()
            invoke(env, "createdb", LOGICAL)
            invoke(
                env,
                "pg_restore",
                "--dbname",
                LOGICAL,
                "--no-owner",
                "--no-acl",
                "--single-transaction",
                dump,
            )
            install_groups(connection(env, LOGICAL))
            verify(env, api, config, state, LOGICAL)
            logical = round(time.monotonic() - started, 3)
            reference = checkpoint(
                dsn, archive, lambda: after_cut(env, api, config, state, root / "rights.ndp")
            )
        result = recover(root, cold, archive, api, config, target, state, reference)
    return {
        **result,
        "logical_to_verified_seconds": logical,
        "dump_bytes": dump.stat().st_size,
        "verified_base": True,
        "non_owner_roles": 2,
        "receipts": 2,
        "erased": 2,
        "late_erasure_reapplied": True,
        "replay_after_erasure": 410,
        "active_lines": 1,
        "duplicate_charges": 0,
        "cross_tenant_read": False,
        "after_restore_point_discarded": True,
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="nd-dr-") as directory:
        print(json.dumps(drill(Path(directory)), indent=2))
