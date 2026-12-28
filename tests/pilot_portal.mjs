import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { decode, snapshot } from "../web/pilot/math.ts";

export async function pilotPortal(page, expected, example = false) {
  const panel = page.locator(".pilot-tool");
  await panel.getByText("Проверить цели пилота").click();
  await panel.getByText("Как читать результат").waitFor();
  const data = page.waitForEvent("download");
  await panel.getByRole("button", { name: "Сохранить срез" }).click();
  const file = await data;
  const report = decode(readFileSync(await file.path(), "utf8"));
  assert.equal(
    file.suggestedFilename(),
    "netdoctor-pilot-" + report.month + ".json",
  );
  await file.delete();
  if (expected)
    assert.deepEqual(report, snapshot(expected, null, report.source === "lab"));
  if (example) {
    assert.equal(report.source, "lab");
    for (const arm of ["usual", "assisted"]) {
      assert.equal(report.groups[arm].cases, 3);
      assert.equal(report.groups[arm].solved, 3);
      assert.ok(BigInt(report.groups[arm].cost) > 0n);
    }
    if (process.env.ND_CAPTURES)
      await panel.screenshot({
        path: join(process.env.ND_CAPTURES, "preview-pilot.png"),
      });
  }
  const task = page.waitForEvent("download");
  await panel.getByRole("link", { name: "Скачать калькулятор" }).click();
  const calc = await task;
  assert.equal(calc.suggestedFilename(), "Pilot.html");
  assert.ok(
    readFileSync(await calc.path()).equals(
      readFileSync("dist/pilot/NetDoctor.html"),
    ),
  );
  await calc.delete();
  const size = page.viewportSize();
  await page.setViewportSize({ width: 360, height: 780 });
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await page.setViewportSize(size);
  await panel.getByText("Проверить цели пилота").click();
}
