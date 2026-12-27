import hashlib
import json
import math
import tempfile
import time
from pathlib import Path

import httpx

from control.lab import HOSTS, points, publish
from tests.live import binary, desktop


def main():
    first = []
    series = []
    with (
        points((8711, 8712)) as (_, keys),
        httpx.Client(timeout=2, trust_env=False) as http,
        tempfile.TemporaryDirectory() as root,
    ):
        for index in range(20):
            publish(http, keys, HOSTS)
            start = time.monotonic()
            with desktop(Path(root) / str(index)) as call:
                call(
                    "begin",
                    settings={
                        "symptom": "call",
                        "background": False,
                        "duration_secs": 120,
                        "budget_kb": 3000,
                        "gateway": False,
                        "radio": False,
                    },
                )
                for n in range(5):
                    if n:
                        time.sleep(2.02)
                    active = call("state")["active"]
                    sample = active["session"]["intervals"][-1]["samples"][-1]
                    assert sample["health"] == ["up", "up"]
                    assert "hit" in sample["alpha"] and "hit" in sample["beta"]
                    assert "hit" in sample["dns"] and "hit" in sample["tcp"]
                    assert sample["gateway"] == {"absent": "denied"} and not sample["load_bytes"]
                    if n == 0:
                        first.append(time.monotonic() - start)
                series.append(time.monotonic() - start)
                done = call("stop")
                report = call("open", id=done["last"])
                assert (
                    sum(item["alpha"]["attempts"] for item in report["summary"]["intervals"]) >= 5
                )
                assert not call("transfers")
    i = math.ceil(len(first) * 0.95) - 1
    print(
        json.dumps(
            {
                "sessions": len(first),
                "binary_sha256": hashlib.sha256(binary().read_bytes()).hexdigest(),
                "p95_first_pair_seconds": round(sorted(first)[i], 4),
                "p95_five_pairs_seconds": round(sorted(series)[i], 4),
                "p95_under_60_seconds": sorted(first)[i] <= 60,
                "loopback": True,
                "gateway": False,
                "radio": False,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
