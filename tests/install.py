import json
import os
import subprocess
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.middleware.cors import CORSMiddleware

from common.publication import Publication
from control.point import create_app
from release.catalog import publish
from server.app import create
from tests.api_helpers import isolated, restricted
from tests.live import serve


def fixture(work: Path) -> Publication:
    if root := os.getenv("ND_INSTALL_SAMPLE"):
        return Publication.open(Path(root), os.environ["ND_PUBLICATION_KEY"], allow_test=True)
    file = work / "image"
    file.write_bytes(b"koly" + bytes(508))
    return publish(
        {"macos-aarch64": file},
        work / "catalog",
        Ed25519PrivateKey.generate(),
        "Lab",
        "test",
        "0.1.0",
    )


def main():
    point = create_app()
    point.add_middleware(
        CORSMiddleware, allow_origin_regex=r"http://127\.0\.0\.1:[0-9]+", allow_methods=["HEAD"]
    )
    with (
        tempfile.TemporaryDirectory() as work,
        isolated(os.environ["ND_TEST_DATABASE_URL"]) as dsn,
        serve(point, 0) as port,
    ):
        publication = fixture(Path(work))
        origin = f"http://127.0.0.1:{port}"
        application = create(
            restricted(dsn), Fernet.generate_key(), web_point=origin, publication=publication
        )
        with serve(application, 0) as web:
            config = {
                "url": f"http://127.0.0.1:{web}/install/",
                "point": origin,
                "hash": publication.artifacts[0].sha256,
            }
            subprocess.run(
                ["node", "tests/install.mjs"], input=json.dumps(config), text=True, check=True
            )


if __name__ == "__main__":
    main()
