import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from common.files import private
from deploy.company.plan import Deployment
from deploy.offline import FILES, TARGETS, manifest
from tests.deployment_fixture import plan


def run(bundle: Path | None):
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)

        def hashes(names):
            return {key: hashlib.sha256(key.encode()).hexdigest() for key in names}

        if bundle is None:
            bundle = root / "servers.json"
            private(
                bundle,
                json.dumps(
                    {
                        "format": "servers.v1",
                        "architecture": "arm64",
                        "images": hashes(TARGETS),
                        "files": hashes(FILES),
                    }
                ).encode(),
            )
        data = manifest(bundle)
        source = Deployment.model_validate(plan(5432))
        page = Path("dist/planner/NetDoctor.html")
        if data["format"] == "servers.v2":
            candidate = bundle.with_name("plan.html")
            assert not candidate.is_symlink() and candidate.read_bytes() == page.read_bytes()
            assert hashlib.sha256(page.read_bytes()).hexdigest() == data["files"]["plan.html"]
            page = candidate
        options = {
            "page": str(page),
            "file": str(bundle),
            "deployment": source.model_dump(exclude_none=True),
        }
        rendered = subprocess.run(
            ["node", "tests/planner.mjs"],
            input=json.dumps(options),
            text=True,
            check=True,
            stdout=subprocess.PIPE,
            timeout=90,
        )
        payload = json.loads(rendered.stdout)
        assert len(payload) == 3

        def verify(path, reference, allow=True):
            args = [sys.executable, "-m", "deploy.company", "check-plan", "--plan", path]
            if reference:
                args += ["--bundle", reference]
            result = subprocess.run(args, capture_output=True, timeout=20, check=False, text=True)
            assert allow == (result.returncode == 0), result.stderr[-300:]
            if not allow:
                assert not result.stdout
                return
            summary = json.loads(result.stdout)
            assert summary["plan"] == "valid" and summary["matched_bundle"] == bool(reference)
            assert all(
                key not in result.stdout for key in ("example.org", "nd_owner", "north", "2001:")
            )

        for index, content in enumerate(payload):
            path = root / f"plan{index}.json"
            private(path, content.encode())
            draft = Deployment.load(path)
            if index == 0:
                assert draft.environment == "staging"
                assert draft.site == source.site and draft.database == source.database
                assert draft.east == source.east and draft.west == source.west
                draft.verify_bundle(bundle)
                verify(path, bundle)
                verify(path, None, False)
                other = root / "other.json"
                changed = {**data["images"], "point": hashlib.sha256(b"replacement").hexdigest()}
                private(other, json.dumps({**data, "images": changed}).encode())
                verify(path, other, False)
            elif index == 1:
                assert draft.environment == "production" and draft.administrator == "staff"
                verify(path, bundle)
            else:
                assert draft == source
                verify(path, None)
                verify(path, bundle, False)
        print(
            "План установки · проверены закрытые файлы, повторное открытие, четыре ширины, два способа поставки, обе среды и подмена описи."
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path)
    run(parser.parse_args().manifest)
