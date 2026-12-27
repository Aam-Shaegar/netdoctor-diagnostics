import ast
import io
import subprocess
import tokenize
from importlib import import_module
from pathlib import Path

from tree_sitter import Language, Parser

GRAMMAR = {
    ".rs": "rust",
    ".toml": "toml",
    ".sql": "sql",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".css": "css",
    ".ts": "typescript",
    ".mjs": "typescript",
    ".js": "typescript",
    ".tsx": "typescript",
    ".html": "html",
    ".svg": "html",
}


def comments(name: str, data: bytes) -> list[int]:
    suffix = Path(name).suffix
    if name.endswith("Cargo.lock"):
        suffix = ".toml"
    if suffix == ".py":
        rows = [
            t.start[0]
            for t in tokenize.tokenize(io.BytesIO(data).readline)
            if t.type == tokenize.COMMENT
        ]
        for n in ast.walk(ast.parse(data)):
            if (
                isinstance(n, ast.Expr)
                and isinstance(n.value, ast.Constant)
                and isinstance(n.value.value, str)
            ):
                rows.append(n.lineno)
        return rows
    if suffix in GRAMMAR:
        lang = GRAMMAR[suffix]
        module = import_module("tree_sitter_" + lang)
        method = "language"
        if lang == "typescript":
            method = "language_tsx" if suffix == ".tsx" else "language_typescript"
        tree = Parser(Language(getattr(module, method)())).parse(data)
        nodes = [tree.root_node]
        rows = []
        while nodes:
            node = nodes.pop()
            if "comment" in node.type:
                rows.append(node.start_point.row + 1)
            nodes.extend(node.children)
        return rows
    if suffix == ".nsi":
        return [
            i
            for i, line in enumerate(data.splitlines(), 1)
            if line.lstrip().startswith((b"#", b";", b"/*"))
        ]
    if name.endswith(
        ("Dockerfile", ".dockerignore", ".gitignore", ".gitattributes", "Caddyfile")
    ) or suffix in {".sh", ".ps1", ".txt"}:
        return [i for i, line in enumerate(data.splitlines(), 1) if line.lstrip().startswith(b"#")]
    return []


def main() -> None:
    failures = []
    for path in subprocess.check_output(["git", "ls-files", "-z"]).decode().split("\0"):
        if not path or not Path(path).exists():
            continue
        failures.extend(f"{path}:{line}" for line in comments(path, Path(path).read_bytes()))
    if failures:
        raise SystemExit("Комментарии в исходниках " + ", ".join(failures))
    print("Комментарии в коде не обнаружены")


if __name__ == "__main__":
    main()
