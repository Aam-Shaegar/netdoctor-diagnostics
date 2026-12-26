import json
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import UUID

import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from server.manage import private


class Receiver:
    def __init__(self, directory: Path):
        self.app = FastAPI()
        self.access = secrets.token_urlsafe(32)
        self.storage = directory / "tickets.sqlite"
        self.fail = ""
        self.calls = 0
        with closing(sqlite3.connect(self.storage)) as conn:
            conn.execute("CREATE TABLE events(id TEXT PRIMARY KEY,body TEXT)")

        @self.app.middleware("http")
        async def auth(request: Request, call_next):
            if request.headers.get("authorization") != "Bearer " + self.access:
                return Response(status_code=401)
            return await call_next(request)

        @self.app.get("/tickets/v1/cases/{reference}")
        def case(reference: str):
            if reference == "missing":
                return Response(status_code=404)
            return {"reference": reference, "line": "lab-line"}

        @self.app.get("/tickets/v1/events/{event}")
        def check(event: UUID):
            with closing(sqlite3.connect(self.storage)) as conn:
                row = conn.execute("SELECT body FROM events WHERE id=?", (str(event),)).fetchone()
            if not row:
                return Response(status_code=404)
            return {"ack": str(event), "version": json.loads(row[0])["version"]}

        @self.app.post("/tickets/v1/events")
        async def record(request: Request):
            self.calls += 1
            body = await request.json()
            if (
                body.get("schema") != "ticket.v1"
                or request.headers.get("idempotency-key") != body.get("id")
                or set(body)
                != {
                    "id",
                    "version",
                    "schema",
                    "reference",
                    "line",
                    "kind",
                    "occurred_at",
                    "hour_utc",
                    "resolution",
                }
            ):
                return Response(status_code=422)
            if self.fail == "reject":
                return Response(status_code=403)
            raw = json.dumps(body, sort_keys=True)
            with closing(sqlite3.connect(self.storage)) as conn, conn:
                conn.execute("INSERT OR IGNORE INTO events VALUES(?,?)", (body["id"], raw))
                row = conn.execute("SELECT body FROM events WHERE id=?", (body["id"],)).fetchone()
                if row[0] != raw:
                    return Response(status_code=409)
            if self.fail == "lost":
                return Response(status_code=503)
            if self.fail == "wrong":
                return JSONResponse({"ack": "wrong", "version": 1})
            return {"ack": body["id"], "version": body["version"]}

    def configure(self, dsn, port: int) -> Path:
        with psycopg.connect(dsn) as conn:
            conn.execute("UPDATE organizations SET integration=true WHERE slug='north'")
        path = self.storage.parent / "partners"
        private(
            path,
            json.dumps(
                {"north": {"origin": f"http://127.0.0.1:{port}", "access": self.access}}
            ).encode(),
        )
        return path

    def missing(self, event):
        with closing(sqlite3.connect(self.storage)) as conn, conn:
            conn.execute("DELETE FROM events WHERE id=?", (event,))

    def events(self):
        with closing(sqlite3.connect(self.storage)) as conn:
            return [
                json.loads(row[0]) for row in conn.execute("SELECT body FROM events ORDER BY rowid")
            ]
