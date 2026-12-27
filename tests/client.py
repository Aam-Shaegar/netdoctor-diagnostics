import json
import os
import subprocess
from contextlib import contextmanager
from pathlib import Path


def binary(name="netdoctor"):
    root = Path(os.environ.get("CARGO_TARGET_DIR", "target"))
    folder = os.getenv("ND_PROFILE", "debug")
    return root / folder / (name + ".exe" if os.name == "nt" else name)


@contextmanager
def desktop(directory):
    proc = subprocess.Popen(
        [binary(), "stdio"],
        env={**os.environ, "ND_LOCAL_DIR": str(directory)},
        text=True,
        encoding="utf-8",
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )

    def call(op, **fields):
        proc.stdin.write(json.dumps({"op": op, **fields}) + "\n")
        proc.stdin.flush()
        result = json.loads(proc.stdout.readline())
        if "error" in result:
            raise RuntimeError(result["error"])
        return result["value"]

    try:
        yield call
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)
        proc.stdout.close()
        assert proc.returncode == 0
