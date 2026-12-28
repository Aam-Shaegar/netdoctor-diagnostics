import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet
from fastapi.middleware.cors import CORSMiddleware

from common.publication import Publication
from control.point import create_app
from release.catalog import publish
from release.combine import combine
from release.package import initialize, signing_key
from server.app import create
from tests.api_helpers import isolated, restricted
from tests.live import serve


def fixture(work: Path) -> Publication:
    if root := os.getenv("ND_INSTALL_SAMPLE"):
        return Publication.open(Path(root), os.environ["ND_PUBLICATION_KEY"], allow_test=True)
    return combine(**parts(work))


def parts(root: Path):
    result = {
        "channel": "test",
        "version": "0.2.0",
        "publisher": "Служба связи",
        "root": root / "delivery",
        "key": root / "private" / "catalog.key",
    }
    initialize(result["key"])
    for platform, target, payload in (
        ("macos", "macos-aarch64", b"koly" + bytes(508)),
        ("windows", "windows-x86_64", b"MZNullsoftInst" + bytes(480)),
    ):
        private = root / "private" / f"{platform}.key"
        initialize(private)
        installer = root / f"{platform}.installer"
        installer.write_bytes(payload)
        output = root / platform
        publish(
            {target: installer},
            output,
            signing_key(private),
            result["publisher"],
            result["channel"],
            result["version"],
        )
        result[platform] = output
        result[platform + "_trust"] = private.with_suffix(".hex")
    return result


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
                "hashes": {
                    file: hashlib.sha256(data).hexdigest()
                    for file, data in publication.contents.items()
                },
            }
            subprocess.run(
                ["node", "tests/install.mjs"], input=json.dumps(config), text=True, check=True
            )


if __name__ == "__main__":
    main()
