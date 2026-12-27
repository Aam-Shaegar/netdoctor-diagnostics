import json
import tempfile
import time
from pathlib import Path

from fastapi import Request, Response

from control.point import create_app
from tests.client import desktop
from tests.live import serve


def main():
    first = create_app()
    attempts = []

    @first.middleware("http")
    async def interrupt(request: Request, call_next):
        if request.url.path in ("/v1/load", "/v1/load/part"):
            attempts.append(request.url.path)
            if len(attempts) == 11:
                return Response(status_code=503)
        return await call_next(request)

    with (
        serve(first, 8711),
        serve(create_app(), 8712),
        tempfile.TemporaryDirectory() as work,
        desktop(Path(work)) as call,
    ):
        settings = {
            "symptom": "slow",
            "background": False,
            "duration_secs": 60,
            "budget_kb": 5000,
            "gateway": False,
            "radio": False,
        }
        call("begin", settings=settings)
        initial = call("state")["active"]["session"]["intervals"][0]
        observation = initial["samples"][0]
        assert all("hit" in observation[key] for key in ("dns", "tcp", "alpha", "beta"))
        assert observation["gateway"] == {"absent": "denied"}
        assert not attempts and not observation["load_bytes"]
        for _ in range(2):
            call("authorize_load")
            time.sleep(2.07)
            assert not call("state")["active"]["paused"]
        item = call("open", id=call("stop")["last"])
        span = item["summary"]["intervals"][0]
        assert span["tcp"]["attempts"] >= 3 and not span["tcp"]["missed"]
        assert not call("transfers")
        if attempts:
            assert attempts == ["/v1/load/part"] * 11
            assert span["load_bytes"] == 262144 + 2 * 32768 and span["load_failures"] == 1
        else:
            assert span["load_failures"] == 2
            assert span["load_bytes"] == 0
        print(
            json.dumps(
                {
                    "tcp_attempts": span["tcp"]["attempts"],
                    "dns_attempts": span["dns"]["attempts"],
                    "alpha": span["alpha"]["attempts"],
                    "beta": span["beta"]["attempts"],
                    "load_bytes": span["load_bytes"],
                    "load_failures": span["load_failures"],
                    "load_requests": len(attempts),
                    "sent": 0,
                }
            )
        )


if __name__ == "__main__":
    main()
