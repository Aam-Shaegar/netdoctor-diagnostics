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
export async function studio(notices) {
  const { outputFiles } = await build({
    entryPoints: ["web/studio/app.tsx"],
    outdir: "dist/studio",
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
  ];
  const head =
    '<!doctype html><html lang="ru"><head><meta charset="utf-8">' +
    '<meta name="viewport" content="width=device-width,initial-scale=1">' +
    '<meta name="referrer" content="no-referrer">' +
    '<meta http-equiv="Content-Security-Policy" content="' +
    rules.join("; ") +
    '">' +
    "<title>NetDoctor · Настройка компании</title><style>" +
    css +
    "</style></head>";
  const content =
    '<body><div id="root"></div><noscript>Для настройки нужен браузер с JavaScript.</noscript>' +
    '<details class="credits frame"><summary>Компоненты и уведомления</summary><pre>' +
    escape([...notices, ...external].join("\n")) +
    "</pre></details><script>" +
    js +
    "</script></body></html>";
  await mkdir("dist/studio", { recursive: true });
  await writeFile("dist/studio/NetDoctor.html", head + content);
}
