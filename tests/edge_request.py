import json
import ssl
import sys
import time

import httpx


def main():
    context = ssl.create_default_context(cadata=sys.stdin.read())
    with httpx.Client(
        base_url="https://localhost", verify=context, trust_env=False, timeout=4
    ) as http:
        for i in range(50):
            try:
                status = http.get("/internal/metrics").status_code
                break
            except httpx.ConnectError:
                if i == 49:
                    raise
                time.sleep(0.1)
        assert status == 404
        assert http.get("/openapi.json").status_code == 404
        assert http.get("/health/ready").status_code == 404
        if sys.argv[1] == "cabinet":
            assert http.get("/portal/").status_code == 200
            assert http.get("/install/").status_code == 200
            unavailable = http.get("/downloads/catalog.json")
            assert unavailable.status_code == 404
            assert unavailable.json() == {"error": "artifact_unavailable"}
            assert http.get("/api/v1/cases").status_code == 401
            assert http.post("/api/v1/sessions", content=b"x" * 131073).status_code == 413
        else:
            assert http.head("/v1/ping").status_code == 204
            assert len(http.get("/v1/load").content) == 262144
            assert len(http.get("/v1/load/part").content) == 32768
            event = {"site": "lab", "alpha": True, "beta": False, "at": int(time.time())}
            assert http.post("/internal/v1/witness", json=event).status_code == 403
            assert http.get("/internal/v1/witness").status_code == 404
        print(
            json.dumps(
                {
                    "component": sys.argv[1],
                    "local_tls": True,
                    "metrics_hidden": True,
                    "private_api_hidden": True,
                }
            )
        )


if __name__ == "__main__":
    main()
