import { readFileSync } from "node:fs";
import { notices } from "../notices.mjs";
import { page } from "../studio/build.mjs";

const data = JSON.parse(readFileSync(0, "utf8"));
const html = await page(notices, "handbook", "Руководство", data);
process.stdout.write(html);
