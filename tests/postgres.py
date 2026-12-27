import subprocess
import sys
import tempfile
from pathlib import Path

from deploy.localdb import cluster


def main():
    with (
        tempfile.TemporaryDirectory(dir="/tmp", prefix="nd-pg-") as directory,
        cluster(Path(directory)) as env,
    ):
        env["ND_TEST_GROUPS"] = env["PGHOST"]
        for arguments in (
            ["pytest", "-q"],
            ["tests.live"],
            ["tests.portal"],
            ["tests.install"],
            ["tests.connection"],
        ):
            subprocess.run([sys.executable, "-m", *arguments], check=True, env=env)


if __name__ == "__main__":
    main()
