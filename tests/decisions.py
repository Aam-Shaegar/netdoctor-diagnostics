import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def scenario(target: Path, model: Path) -> dict[str, object]:
    suffix = ".exe" if sys.platform == "win32" else ""
    client = target / ("netdoctor" + suffix)
    manager = target / ("nd-model" + suffix)
    public = model / "public.hex"
    version = json.loads((model / "manifest.json").read_bytes())["version"]
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        store = root / "models"

        def control(command, *args):
            return subprocess.check_output([manager, command, store, *args], timeout=30)

        def audit(*args):
            return json.loads(subprocess.check_output([manager, "audit", root, *args], timeout=30))

        def evaluate(op, **extra):
            data = json.dumps({"op": op, **extra}).encode() + b"\n"
            result = subprocess.check_output(
                [client, "stdio"], input=data, env={**os.environ, "ND_LOCAL_DIR": work}, timeout=30
            )
            return json.loads(result)["value"]

        control("install", public, model)
        report = evaluate("replay")
        session = report["session"]["id"]
        predictions = report["predictions"]
        if not predictions or predictions[-1].get("version") != version:
            raise RuntimeError(
                "Теневое решение не получено. Проверьте срок комплекта и "
                "ND_MODEL_PUBLIC_KEY при сборке выбранного клиента."
            )
        assert predictions[-1]["shadow"]
        assert report["summary"]["refined"]["model"] is None
        assert report == evaluate("open", id=session) and len(audit(version)) == 1
        control("disable-recommendations")
        disabled = evaluate("open", id=session)
        assert disabled["summary"]["refined"]["cause"] is None
        control("enable-recommendations")
        control("disable-model")
        rules = evaluate("open", id=session)
        assert (
            rules["summary"] == report["summary"]
            and rules["predictions"][0]["status"] == "disabled"
        )
        control("enable-model")
        assert evaluate("open", id=session) == report
        trail = audit()
        assert len(trail) == 4 and len(audit(version)) == 3
        assert all(row["result"]["rules"] == report["summary"]["rules"] for row in trail)
        assert len({row["result"]["input_sha256"] for row in trail}) == 1
        metrics = subprocess.check_output([manager, "stats", root, version], timeout=30)
        assert not json.loads(metrics)["latest_12h"]["episodes"]
        assert session.encode() not in metrics and b"input_sha256" not in metrics
        assert evaluate("transfers") == []
        evaluate("delete", id=session)
        assert not audit()
    return {
        "version": version,
        "decisions": len(trail),
        "model_decisions": 3,
        "sent": 0,
        "after_delete": 0,
        "shadow": True,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Проверка решений клиента на примере E8")
    parser.add_argument("--profile", choices=("debug", "release"), default="release")
    parser.add_argument("--bundle", type=Path, default=os.getenv("ND_MODEL_BUNDLE"))
    args = parser.parse_args()
    if not args.bundle:
        parser.error("Укажите комплект модели через --bundle или ND_MODEL_BUNDLE")
    directory = Path(os.environ.get("CARGO_TARGET_DIR", "target")) / args.profile
    try:
        result = scenario(directory, args.bundle)
    except FileNotFoundError:
        parser.error("Проверьте выбранное окружение сборки и файлы модели")
    except RuntimeError as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
