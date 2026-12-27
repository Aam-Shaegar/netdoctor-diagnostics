import argparse
import os
import unicodedata
from pathlib import Path


def roots() -> dict[str, str]:
    home = Path.home()
    here = Path.cwd()
    folders = {
        "/build/home": home,
        "/build/project": here,
        "/build/toolchain": Path(os.getenv("RUSTUP_HOME", home / ".rustup")),
        "/build/registry": Path(os.getenv("CARGO_HOME", home / ".cargo")),
        "/build/target": Path(os.getenv("CARGO_TARGET_DIR", here / "target")),
    }
    pairs = {}
    for dest, folder in folders.items():
        for variant in (folder.absolute(), folder.resolve()):
            if variant.parent == variant:
                raise ValueError("Каталог сборки не должен совпадать с корнем диска")
            for raw in (str(variant), variant.as_posix()):
                if any(c in raw for c in ("\n", "\r", "\x1f", "=")):
                    raise ValueError("Недопустимый путь сборки")
                pairs[raw] = dest
    return pairs


def flags() -> str:
    remap = roots()
    return "\x1f".join(f"--remap-path-prefix={src}={remap[src]}" for src in sorted(remap, key=len))


def inspect(path: Path) -> None:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 256 * 1024 * 1024:
        raise ValueError("Нужен обычный файл поставки")
    data = path.read_bytes()
    markers = {
        unicodedata.normalize(form, root).encode(encoding)
        for root in roots()
        for encoding in ("utf-8", "utf-16-le")
        for form in ("NFC", "NFD")
    }
    if any(entry in data for entry in markers):
        raise ValueError(f"{path.name} содержит локальный путь. Пересоберите комплект")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--flags", action="store_true")
    parser.add_argument("files", nargs="*", type=Path)
    args = parser.parse_args()
    if args.flags and not args.files:
        print(flags())
    elif args.files and not args.flags:
        for path in args.files:
            inspect(path)
        print("Проверено файлов", len(args.files))
    else:
        parser.error("Нужен режим --flags или список файлов")


if __name__ == "__main__":
    main()
