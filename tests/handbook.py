import argparse
import subprocess
import tempfile
from pathlib import Path

from tools.handbook import build


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--book", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        book = args.book or root / "Руководство.html"
        if not args.book:
            build(book)
        subprocess.run(
            ["node", "tests/handbook.mjs", book.resolve(), root], timeout=150, check=True
        )


if __name__ == "__main__":
    main()
