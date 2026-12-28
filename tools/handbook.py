import argparse
import html
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt

from tools.documentation import ROOT, check, sections

PARSER = MarkdownIt("commonmark", {"html": False}).enable("table")
ORIGIN = "https://github.com/Aam-Shaegar/netdoctor-diagnostics"
GROUPS = {
    "Начало работы": "readme operations-preview operations-studio operations-company operations-launch",
    "Абонент и поддержка": "user-install user-connection user-subscriber user-provider",
    "Команда и отчёты": "operations-team operations-activity operations-reporting operations-pilot",
    "Установка": "operations-planner operations-commissioning operations-offline operations-deployment operations-access operations-points operations-verification",
    "Эксплуатация": "operations-monitoring operations-owner operations-maintenance operations-permissions operations-recovery operations-organization operations-release operations-catalog",
    "Интеграции и API": "integrations-tickets api-install api-sharing api-outcomes api-changes",
    "Данные и качество": "domain ml-features ml-catalog ml-review ml-prospect testing",
    "Разработка": "architecture decisions-001-episodes decisions-002-storage decisions-003-native decisions-004-load contributing changelog",
}


def slug(path: str) -> str:
    return path.removeprefix("docs/").removesuffix(".md").lower().replace("/", "-")


def link(path, ref, revision):
    url = urlsplit(ref)
    if url.scheme:
        return ref
    target = ROOT / path
    if url.path:
        target = (target.parent / unquote(url.path)).resolve()
    name = target.relative_to(ROOT).as_posix()
    if name.endswith(".md"):
        return "#" + slug(name) + ("/" + url.fragment if url.fragment else "")
    return f"{ORIGIN}/blob/{revision}/{name}" + ("#" + url.fragment if url.fragment else "")


def diagram(source: str) -> str:
    kind, *lines = source.strip().splitlines()
    labels: dict[str, str] = {}
    result = ['<figure class="scheme">']
    for raw in lines:
        line = raw.strip()
        if not line or line == "end":
            continue
        if kind == "flowchart LR":
            for key, caption in re.findall(r"(\w+)\[([^\]]+)\]", line):
                labels[key] = caption.strip("()")
            item = re.fullmatch(r"(\w+) -->(?:\|(.+)\|)? (\w+)", re.sub(r"\[[^\]]+\]", "", line))
            if not item:
                raise ValueError(line)
            start, action, finish = item.groups()
            left, right = labels[start], labels[finish]
        elif kind == "erDiagram":
            left, edge, right, _, action = line.split()
            left = left + " · 1"
            right = right + " · " + {"||--o{": "0…n", "||--|{": "1…n", "||--o|": "0…1"}[edge]
        elif kind == "sequenceDiagram":
            if line.startswith("participant "):
                key, caption = line[12:].split(" as ", 1)
                labels[key] = caption
                continue
            if line.startswith(("alt ", "else ", "opt ")):
                result.append("<strong>" + html.escape(line.split(" ", 1)[1]) + "</strong>")
                continue
            pair, action = line.split(": ", 1)
            start, finish = re.split(r"-{1,2}>>", pair)
            left, right = labels[start], labels[finish]
        else:
            raise ValueError("Неизвестный тип схемы")
        description = "<small>" + html.escape(action) + "</small>" if action else ""
        result.append(
            f"<div><span>{html.escape(left)}</span> → <span>{html.escape(right)}</span>{description}</div>"
        )
    return "".join(result) + "</figure>"


def chapter(path: str, revision: str) -> dict:
    parts = PARSER.parse((ROOT / path).read_text(encoding="utf-8"))
    code = slug(path)
    items = list(sections(parts))
    if not items or parts[items[0][0]].tag != "h1":
        raise ValueError(f"В руководстве нет заголовка {path}")
    toc = []
    for i, anchor, label in items:
        parts[i].attrSet("id", code + "/" + anchor)
        if parts[i].tag == "h2":
            toc.append({"id": code + "/" + anchor, "title": label})
    for part in parts:
        if part.type == "fence" and part.info == "mermaid":
            part.type = "html_block"
            part.content = diagram(part.content)
        if part.type in {"th_open", "td_open"}:
            align = part.attrs.pop("style", None)
            if align == "text-align:right":
                part.attrSet("class", "numeric")
        for entry in part.children or []:
            if entry.type == "image":
                raise ValueError("Статья не должна загружать изображения")
            if entry.type == "link_open":
                address = link(path, entry.attrGet("href"), revision)
                entry.attrSet("href", address)
                if not address.startswith("#"):
                    entry.attrSet("target", "_blank")
                    entry.attrSet("rel", "noopener noreferrer")
                    entry.attrSet(
                        "title",
                        "Открыть стенд" if address.startswith("http:") else "Открыть в интернете",
                    )
    markup = PARSER.renderer.render(parts, PARSER.options, {})
    return {"id": code, "title": items[0][2], "toc": toc, "html": markup, "source": path}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def library():
    check()
    revision = git("rev-parse", "HEAD")
    paths = [s for s in git("ls-files", "-z").split("\0") if s.endswith(".md")]
    by_id = {slug(p): p for p in paths}
    ordered = {key: group for group, ids in GROUPS.items() for key in ids.split()}
    if not re.fullmatch("[a-f0-9]{40}", revision) or len(by_id) != len(paths):
        raise ValueError("Проверьте версию проекта и имена глав")
    if set(ordered) - set(by_id):
        raise ValueError("Нет ожидаемой главы руководства")
    pages = []
    for key in [*ordered, *sorted(set(by_id) - set(ordered))]:
        pages.append({**chapter(by_id[key], revision), "group": ordered.get(key, "Дополнительно")})
    data = json.loads((ROOT / "package.json").read_bytes())
    return {
        "commit": revision,
        "version": data["version"],
        "working": bool(git("status", "--porcelain", "--untracked-files=no")),
        "pages": pages,
    }


def build(out: Path):
    data = library()
    document = subprocess.check_output(
        ["node", "web/handbook/build.mjs"],
        cwd=ROOT,
        input=json.dumps(data, ensure_ascii=False).encode(),
        timeout=90,
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("xb") as target:
        target.write(document)
    return len(data["pages"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Собрать справочник NetDoctor и форму памятки абонента"
    )
    parser.add_argument("--out", type=Path, required=True, help="Имя нового файла .html")
    result = parser.parse_args()
    if result.out.suffix.lower() != ".html":
        parser.error("Укажите расширение .html")
    try:
        count = build(result.out)
    except FileExistsError:
        parser.error("Файл уже существует. Выберите новое имя")
    print("Собрано глав", count)
