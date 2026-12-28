import { createHash } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import { build } from "esbuild";

function source(text) {
  return "'sha256-" + createHash("sha256").update(text).digest("base64") + "'";
}
function escape(text) {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}
export async function page(notices, name, title, payload) {
  const outdir = "dist/" + name;
  const { outputFiles } = await build({
    entryPoints: ["web/" + name + "/app.tsx"],
    outdir,
    bundle: true,
    minify: true,
    write: false,
    target: ["safari16", "chrome110"],
    format: "iife",
    legalComments: "external",
    define: { "process.env.NODE_ENV": '"production"' },
  });
  const js = outputFiles.find((f) => f.path.endsWith(".js"))?.text;
  const css = outputFiles.find((f) => f.path.endsWith(".css"))?.text;
  const external = outputFiles
    .filter((f) => f.path.endsWith(".LEGAL.txt"))
    .map((f) => f.text);
  if (!js || !css || /<\/script/i.test(js) || /<\/style/i.test(css))
    throw Error("Нет безопасного содержимого для автономной страницы");
  const rules = [
    "default-src 'none'",
    "script-src " + source(js),
    "style-src " + source(css),
    "base-uri 'none'",
    "form-action 'none'",
    "connect-src 'none'",
    "object-src 'none'",
    ...(payload ? ["img-src data:"] : []),
  ];
  const head =
    '<!doctype html><html lang="ru"><head><meta charset="utf-8">' +
    '<meta name="viewport" content="width=device-width,initial-scale=1">' +
    '<meta name="referrer" content="no-referrer">' +
    '<meta http-equiv="Content-Security-Policy" content="' +
    rules.join("; ") +
    '">' +
    "<title>NetDoctor · " +
    escape(title) +
    "</title><style>" +
    css +
    "</style></head>";
  const data = payload
    ? '<script id="pages" type="application/json">' +
      JSON.stringify(payload).replaceAll("<", "\\u003c") +
      "</script>"
    : "";
  const content =
    '<body><div id="root"></div><noscript>Для настройки нужен браузер с JavaScript.</noscript>' +
    data +
    '<details class="credits frame"><summary>Компоненты и уведомления</summary><pre>' +
    escape([...notices, ...external].join("\n")) +
    "</pre></details><script>" +
    js +
    "</script></body></html>";
  return head + content;
}

export async function studio(
  notices,
  name = "studio",
  title = "Настройка компании",
) {
  const outdir = "dist/" + name;
  const text = await page(notices, name, title);
  await mkdir(outdir, { recursive: true });
  await writeFile(outdir + "/NetDoctor.html", text);
}
