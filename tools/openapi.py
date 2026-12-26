import argparse
import json
from pathlib import Path

from cryptography.fernet import Fernet

from server.app import create

SCHEMA = Path("docs/api/openapi.json")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    document = create("", Fernet.generate_key()).openapi()
    rendered = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.write:
        SCHEMA.parent.mkdir(parents=True, exist_ok=True)
        SCHEMA.write_text(rendered, encoding="utf-8")
    elif rendered != SCHEMA.read_text(encoding="utf-8"):
        raise SystemExit("Обновите и проверьте контракт OpenAPI")
    print("Маршрутов OpenAPI", len(document["paths"]))


if __name__ == "__main__":
    main()
