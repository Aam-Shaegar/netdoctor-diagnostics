import json
import re
import subprocess
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
PARSER = MarkdownIt().enable("table")


def tokens(path: str):
    return PARSER.parse((ROOT / path).read_text(encoding="utf-8"))


def examples(path: str):
    return [
        json.loads(token.content)
        for token in tokens(path)
        if token.type == "fence" and token.info == "json"
    ]


def sections(page):
    found: set[str] = set()
    for i, block in enumerate(page):
        if block.type != "heading_open":
            continue
        label = "".join(
            node.content
            for node in page[i + 1].children or []
            if node.type in {"text", "code_inline"}
        )
        base = re.sub(r"[^\w -]", "", label.lower()).replace(" ", "-")
        slug = base
        index = 0
        while slug in found:
            index += 1
            slug = f"{base}-{index}"
        found.add(slug)
        yield i, slug, label


def headings(page):
    return {slug for _, slug, _ in sections(page)}


def target(source, reference, tracked, anchors, routes):
    link = urlsplit(reference)
    if link.scheme == "https":
        if not link.hostname or link.username or link.password or link.port not in (443, None):
            raise ValueError("Нужна публичная ссылка на HTTPS без данных доступа")
        return "external"
    if link.scheme == "http" and link.netloc == "127.0.0.1:8710" and link.path in routes:
        return "lab"
    if link.scheme or link.netloc or link.query or link.path.startswith(("/", "\\")):
        raise ValueError("Недопустимый адрес")
    path = ROOT / source
    if link.path:
        path = (path.parent / unquote(link.path)).resolve()
    name = path.relative_to(ROOT).as_posix()
    if name not in tracked:
        raise ValueError("Файл отсутствует в Git")
    if link.fragment:
        fragment = unquote(link.fragment)
        if name in anchors:
            if fragment not in anchors[name]:
                raise ValueError("Заголовок не найден")
        else:
            match = re.fullmatch(r"L(\d+)(?:-L(\d+))?", fragment)
            if not match or not 1 <= int(match[1]) <= int(match[2] or match[1]) <= len(
                path.read_bytes().splitlines()
            ):
                raise ValueError("Нет такого диапазона строк")
    return "internal"


def check():
    files = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    tracked = set(filter(None, files))
    pages = {path: tokens(path) for path in tracked if path.endswith(".md")}
    anchors = {path: headings(page) for path, page in pages.items()}
    routes = set(json.loads((ROOT / "docs/api/openapi.json").read_bytes())["paths"])
    routes.update({"/install/", "/portal/"})
    counts = Counter(pages=len(pages))
    for path, page in sorted(pages.items()):
        for block in page:
            line = block.map[0] + 1 if block.map else 1
            try:
                if block.type == "fence":
                    if block.info == "json":
                        json.loads(block.content)
                        counts["json"] += 1
                    if block.info == "sh":
                        subprocess.run(["sh", "-n"], input=block.content.encode(), check=True)
                        counts["shell"] += 1
                for item in block.children or []:
                    if item.type in {"link_open", "image"}:
                        link = item.attrGet("href" if item.type == "link_open" else "src")
                        if not link:
                            raise ValueError("Пустая ссылка")
                        counts[target(path, link, tracked, anchors, routes)] += 1
            except (ValueError, subprocess.CalledProcessError) as error:
                raise ValueError(f"{path}:{line} — {error}") from error
    return dict(counts)


if __name__ == "__main__":
    print(json.dumps(check(), sort_keys=True))
