export type Chapter = {
  id: string;
  source: string;
  title: string;
  group: string;
  html: string;
  toc: { id: string; title: string }[];
};

export type Library = {
  commit: string;
  version: string;
  working: boolean;
  pages: Chapter[];
};

export const book: Library = JSON.parse(
  document.getElementById("pages")!.textContent!,
);
export const groups = Array.from(new Set(book.pages.map((p) => p.group)));
export const byId = new Map(book.pages.map((p) => [p.id, p]));
export const titleOf = (key: string) => byId.get(key)!.title;
export const source =
  "https://github.com/Aam-Shaegar/netdoctor-diagnostics/tree/" + book.commit;
const fold = (s: string) =>
  s.toLowerCase().replaceAll("ё", "е").replaceAll("‑", "-");

function indexChapter(page: Chapter) {
  const article = new DOMParser().parseFromString(page.html, "text/html");
  const parts = [{ id: page.id, label: page.title, full: "" }];
  for (const el of article.body.children) {
    if (el.tagName === "H2" || el.tagName === "H3") {
      parts.push({ id: el.id, label: el.textContent || page.title, full: "" });
    } else if (el.tagName !== "H1") {
      parts.at(-1)!.full += " " + (el.textContent || "");
    }
  }
  return parts.map((part) => {
    const text = part.full.replace(/\s+/gu, " ").trim();
    return {
      id: part.id,
      label: part.label,
      title: page.title,
      group: page.group,
      text,
      haystack: fold(text),
      heading: fold(part.label),
      key: fold(page.title),
    };
  });
}

type Row = ReturnType<typeof indexChapter>[number];
let index: Row[] | undefined;
export function search(input: string) {
  index ??= book.pages.flatMap(indexChapter);
  const query = fold(input.trim());
  const words = query.split(/\s+/u).filter(Boolean);
  const result = [];
  for (const item of index) {
    const { haystack, heading, key } = item;
    if (
      !words.every(
        (word) =>
          haystack.includes(word) ||
          heading.includes(word) ||
          key.includes(word),
      )
    )
      continue;
    if (
      item.label !== item.title &&
      !words.some((word) => haystack.includes(word) || heading.includes(word))
    )
      continue;
    const rank =
      heading === query
        ? 0
        : heading.includes(query)
          ? 1
          : key === query
            ? 2
            : words.every((word) => heading.includes(word))
              ? 3
              : haystack.includes(query)
                ? 4
                : 5;
    const first = words.find((word) => haystack.includes(word)) || "";
    const start = Math.max(haystack.indexOf(first) - 46, 0);
    const preview =
      (start ? "…" : "") +
      item.text.slice(start, start + 180) +
      (item.text.length > start + 180 ? "…" : "");
    result.push({ item, rank, preview });
  }
  return result.sort((a, b) => a.rank - b.rank);
}

export function locationKey() {
  try {
    return decodeURIComponent(location.hash.slice(1)) || "home";
  } catch {
    return "home";
  }
}
