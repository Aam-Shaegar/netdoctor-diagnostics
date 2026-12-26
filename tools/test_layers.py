import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAYERS = {
    "domain": {"transport", "service", "ports", "repository", "adapters", "app"},
    "ports": {"transport", "service", "repository", "adapters", "app"},
    "service": {"transport", "repository", "adapters", "app"},
    "transport": {"repository", "adapters", "app"},
    "repository": {"transport", "service", "app"},
}


class Layers(unittest.TestCase):
    def test_server(self):
        for path in (ROOT / "server").rglob("*.py"):
            layer = path.relative_to(ROOT / "server").parts[0].split(".")[0]
            if layer not in LAYERS:
                continue
            denied = LAYERS[layer].copy()
            if layer in {"domain", "ports", "service"}:
                denied.update({"psycopg", "psycopg_pool", "fastapi", "httpx", "starlette"})
            if layer == "transport":
                denied.add("psycopg")
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import | ast.ImportFrom):
                    modules = [item.name for item in node.names]
                    if isinstance(node, ast.ImportFrom) and node.module:
                        modules.append(node.module)
                    for name in modules:
                        self.assertFalse(denied.intersection(name.split(".")), (path, node.lineno))

    def test_rust(self):
        for path in (ROOT / "client/src").rglob("*.rs"):
            layer = path.relative_to(ROOT / "client/src").parts[0].split(".")[0]
            if layer not in LAYERS:
                continue
            denied = LAYERS[layer].copy()
            if layer in {"domain", "service"}:
                denied.update({"rusqlite", "tauri", "reqwest", "tract_onnx", "std::net"})
            pattern = r"\b(" + "|".join(sorted(denied)) + r")\s*(::|;)"
            self.assertNotRegex(path.read_text(), re.compile(pattern), str(path))
