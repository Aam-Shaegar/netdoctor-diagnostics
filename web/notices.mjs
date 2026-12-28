import { readFile } from "node:fs/promises";

export const notices = await Promise.all(
  ["react", "react-dom", "scheduler", "lucide-react"].map(
    async (name) =>
      name +
      "\n" +
      (await readFile("node_modules/" + name + "/LICENSE", "utf8")),
  ),
);
