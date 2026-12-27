import json
import tempfile
import time
from pathlib import Path

import httpx
import psycopg

from deploy.localdb import cluster
from server.app import create
from server.database import migrate
from tests.api_helpers import Harness
from tests.live import serve
from tests.performance import summary
from tests.recovery import connection, install_groups


def populate(dsn: str) -> None:
    with psycopg.connect(dsn) as conn:
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        conn.execute(
            """
            INSERT INTO cases(org,id,owner_id,reference,line,status,version,opened_at,arm,finished_at)
            SELECT s.org,gen_random_uuid(),s.id,'Request-'||i,'Line-'||i,'closed',2,t,
                   CASE WHEN i%2=0 THEN 'usual' ELSE 'assisted' END,t + interval '15 minutes'
            FROM staff s JOIN organizations o ON o.id=s.org
            CROSS JOIN generate_series(1,48000) AS i
            CROSS JOIN LATERAL (SELECT '2024-01-02'::date + ((i-1)/12000)*interval '1 month' AS t) dates
            WHERE o.slug='north' AND s.login='agent'
            """
        )
        conn.execute(
            """
            INSERT INTO case_events(org,case_id,id,version,actor,occurred_at,decision,line_result,
                resolution,evidence,customer_confirmed,verified,minutes,visit,infrastructure_minor,install_minor,total_minor)
            SELECT org,id,gen_random_uuid(),2,owner_id,finished_at,'close','normal','unknown','reported',
               false,false,CASE WHEN arm='usual' THEN 10 ELSE 8 END,false,0,0,
               CASE WHEN arm='usual' THEN 1000 ELSE 800 END FROM cases
            """
        )
        conn.execute(
            "INSERT INTO contracts(org,period,cap,line_minor,setup_minor) "
            "SELECT id,'2024-04-01',5000,135,25 FROM organizations WHERE slug='north'"
        )
        conn.execute(
            """
            INSERT INTO service_events(org,receipt_id,case_id,line,period,received_at)
            SELECT org,gen_random_uuid(),id,line,'2024-04-01',opened_at+ n * interval '1 minute'
            FROM cases CROSS JOIN generate_series(1,2) n
            WHERE opened_at>='2024-04-01' AND arm='assisted'
            """
        )
        for relation in ("cases", "case_events", "service_events"):
            conn.execute(psycopg.sql.SQL("ANALYZE {}").format(psycopg.sql.Identifier(relation)))


def measure(http: httpx.Client, api: Harness) -> dict:
    token = (
        http.post("sessions", json=api.credentials("supervisor", factor=True))
        .raise_for_status()
        .json()["token"]
    )
    http.headers["Authorization"] = "Bearer " + token
    times = []
    for _ in range(10):
        start = time.perf_counter()
        result = (
            http.get("quality/monthly", params={"period": "2024-04-01"}).raise_for_status().json()
        )
        times.append(time.perf_counter() - start)
        bill = result["invoice"]
        assert bill["services"] == 12000 and bill["active"] == 6000 and bill["billable"] == 5000
        assert bill["total_minor_exact"] == "675025" and bill["frozen"]
        assert len(result["groups"]) == 2 and abs(result["savings"] - 0.2) < 1e-10
        assert result["repeat_delta"] == 0 and all(
            g["solved"] == g["mature"] == 6000 for g in result["groups"]
        )
    return {
        "synthetic": True,
        "cases": 48000,
        "month_cases": 12000,
        "services": 12000,
        "distinct_lines": 6000,
        "billable_lines": 5000,
        "amount_minor": 675025,
        "latency": summary(times),
    }


def main() -> None:
    with (
        tempfile.TemporaryDirectory(dir="/tmp", prefix="nd-month-") as directory,
        cluster(Path(directory)) as env,
    ):
        dsn = connection(env)
        assert migrate(dsn)
        install_groups(dsn)
        api = Harness(dsn, Path(directory))
        populate(dsn)
        app = create(connection(env, role="nd_api"), api.key)
        with (
            serve(app, 0) as port,
            httpx.Client(
                base_url=f"http://127.0.0.1:{port}/api/v1/", timeout=8, trust_env=False
            ) as http,
        ):
            print(json.dumps(measure(http, api), ensure_ascii=False))


if __name__ == "__main__":
    main()
