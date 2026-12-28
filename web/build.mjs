import { build } from "esbuild";
import { studio } from "./studio/build.mjs";
import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
const notices = await Promise.all(
  ["react", "react-dom", "scheduler", "lucide-react"].map(
    async (name) =>
      name +
      "\n" +
      (await readFile("node_modules/" + name + "/LICENSE", "utf8")),
  ),
);
const mit = notices[0].slice(
  notices[0].indexOf("Permission is hereby granted"),
);
if (!mit.startsWith("Permission is hereby granted"))
  throw Error("Нет текста MIT");
await studio(notices);
await studio(notices, "planner", "План установки");
await studio(notices, "pilot", "Экономика пилота");
for (const name of ["desktop", "portal", "install"]) {
  const outdir = "dist/" + name;
  await mkdir(outdir, { recursive: true });
  await build({
    entryPoints: ["web/" + name + "/app.tsx"],
    outdir,
    bundle: true,
    minify: true,
    target: ["safari16", "chrome110"],
    format: "esm",
    legalComments: "external",
    define: { "process.env.NODE_ENV": '"production"' },
  });
  await copyFile("web/index.html", outdir + "/index.html");
  await copyFile("web/mark.svg", outdir + "/mark.svg");
  const licenses = [...notices];
  if (name === "desktop")
    licenses.push(
      "@tauri-apps/api\n" +
        (await readFile("node_modules/@tauri-apps/api/LICENSE-MIT", "utf8")),
    );
  if (name === "portal")
    licenses.push(
      "qrcode-generator 2.0.4\nMIT License\nCopyright (c) 2009 Kazuhiko Arase\n\n" +
        mit,
    );
  await writeFile(outdir + "/ThirdPartyNotices.txt", licenses.join("\n"));
}
