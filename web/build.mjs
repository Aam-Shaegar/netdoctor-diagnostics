import { build } from "esbuild";
import { copyFile, mkdir } from "node:fs/promises";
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
}
