import json
import math
import os
import secrets
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import httpx
import psycopg

from common.files import private
from deploy.localdb import cluster
from server.app import create
from server.database import migrate
from tests.api_helpers import Harness
from tests.live import issue, serve
from tests.recovery import connection, install_groups

READ_COUNT = 200
REPEATS = 16
CONCURRENCY = 8


def summary(values):
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "p50_ms": round(ordered[math.ceil(0.5 * len(ordered)) - 1] * 1000, 3),
        "p95_ms": round(ordered[math.ceil(0.95 * len(ordered)) - 1] * 1000, 3),
        "maximum_ms": round(ordered[-1] * 1000, 3),
    }


def exercise(api, http, metrics_url, headers):
    auth = http.post("sessions", json=api.credentials()).raise_for_status().json()
    http.headers["Authorization"] = "Bearer " + auth["token"]
    case = (
        http.post("cases", json={"reference": "PERF-1", "line": "synthetic"})
        .raise_for_status()
        .json()["id"]
    )
    payload = api.payload(issue(http, case))
    report_headers = {"Idempotency-Key": payload["key"], "X-ND-Client": "0.1.0"}

    def repeat(_):
        start = time.perf_counter()
        response = http.post("reports", json=payload, headers=report_headers)
        return response.raise_for_status().json()["id"], time.perf_counter() - start

    def read(_):
        start = time.perf_counter()
        detail = http.get("cases/" + case).raise_for_status().json()
        assert len(detail["reports"]) == 1
        return time.perf_counter() - start

    with psycopg.connect(api.dsn) as db:
        db.execute("SELECT id FROM cases WHERE id=%s FOR UPDATE", (case,))
        start = time.perf_counter()
        locked = http.post("reports", json=payload, headers=report_headers)
        delay = time.perf_counter() - start
        assert locked.status_code == 503 and locked.json()["error"] == "dependency_unavailable"
        assert not api.query("SELECT id FROM receipts")
        assert not api.query("SELECT receipt_id FROM service_events")
        assert not api.query("SELECT id FROM grants WHERE consumed_at IS NOT NULL")
    with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        copies = list(pool.map(repeat, range(REPEATS)))
        assert len({key for key, _ in copies}) == 1
        start = time.perf_counter()
        reads = list(pool.map(read, range(READ_COUNT)))
        elapsed = time.perf_counter() - start
    assert api.query("SELECT count(*) FROM receipts") == [(1,)]
    assert api.query("SELECT count(*) FROM active_lines") == [(1,)]
    assert api.query("SELECT count(*) FROM service_events") == [(1,)]
    text = http.get(metrics_url, headers=headers).raise_for_status().text
    assert 'netdoctor_http_requests_total{family="api",status="5xx"} 1.0' in text
    assert (
        'netdoctor_http_requests_total{family="api",status="2xx"} '
        + str(float(READ_COUNT + REPEATS + 3))
        in text
    )
    assert all(
        value not in text
        for value in (case, payload["key"], payload["code"], payload["revoke_key"], auth["token"])
    )
    return {
        "loopback": True,
        "concurrency": CONCURRENCY,
        "case_reads": summary(reads),
        "repeat_requests": summary([delay for _, delay in copies]),
        "reads_per_second": round(READ_COUNT / elapsed, 2),
        "expected_503": 1,
        "lock_failure_seconds": round(delay, 3),
        "rolled_back": True,
        "unexpected_errors": 0,
        "receipts": 1,
        "charged_lines": 1,
        "metrics_checked": True,
    }


def main():
    with (
        tempfile.TemporaryDirectory(dir="/tmp", prefix="nd-bench-") as directory,
        cluster(Path(directory)) as env,
    ):
        root = Path(directory)
        dsn = connection(env)
        assert migrate(dsn)
        install_groups(dsn)
        api = Harness(dsn, root)
        key = secrets.token_urlsafe(32)
        path = root / "metrics"
        private(path, key.encode())
        with patch.dict(os.environ, {"ND_METRICS_FILE": str(path)}):
            app = create(connection(env, role="nd_api"), api.key)
        with (
            serve(app, 0) as port,
            httpx.Client(
                base_url=f"http://127.0.0.1:{port}/api/v1/", timeout=8, trust_env=False
            ) as http,
        ):
            results = exercise(
                api,
                http,
                f"http://127.0.0.1:{port}/internal/metrics",
                {"Authorization": "Bearer " + key},
            )
        print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
