import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { createHash } from "node:crypto";

const { url, point, hashes } = JSON.parse(readFileSync(0, "utf8"));
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 960 },
    locale: "ru-RU",
    acceptDownloads: true,
  });
  page.setDefaultTimeout(7500);
  const requests = [];
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.name));
  page.on("request", (r) => requests.push([r.method(), r.url()]));
  await page.goto(url);
  const click = (name) =>
    page.getByRole("button", { name, exact: true }).click();
  const visible = (value) => page.getByText(value).first().waitFor();
  const capture = async (name, width) => {
    await page.setViewportSize({ width, height: 920 });
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth > innerWidth,
      ),
      false,
    );
    const height = await page.evaluate(
      () => document.documentElement.scrollHeight,
    );
    await page.setViewportSize({ width, height });
    if (process.env.ND_CAPTURES)
      await page.screenshot({
        path: join(process.env.ND_CAPTURES, name + ".png"),
        fullPage: false,
      });
  };
  await visible("Только для испытаний");
  assert.equal(requests.filter((r) => r[1].startsWith(point)).length, 0);
  await capture("install", 1440);
  await capture("install-phone", 390);
  await capture("install-small", 320);
  await page.setViewportSize({ width: 1230, height: 860 });
  await page.getByText("Как проверить установщик").click();
  const targets = Object.keys(hashes);
  assert.equal(await page.locator("a[download]").count(), targets.length);
  for (const filename of targets) {
    if (!filename.startsWith("catalog.")) await visible(hashes[filename]);
    const download = page.waitForEvent("download");
    await page.locator('a[href="/downloads/' + filename + '"]').click();
    const file = await download;
    assert.equal(file.suggestedFilename(), filename);
    assert.equal(
      createHash("sha256")
        .update(readFileSync(await file.path()))
        .digest("hex"),
      hashes[filename],
    );
    await file.delete();
  }
  await click("Проверить доступность");
  await visible(/Получен ответ за/);
  assert.deepEqual(
    requests.filter((r) => r[1].startsWith(point)),
    [["HEAD", point + "/v1/ping"]],
  );
  await page.route(point + "/v1/ping", (route) => route.abort());
  await click("Повторить запрос");
  await visible("Ответ не получен");
  const count = requests.length;
  await click("У меня есть код");
  const input = page.getByLabel("Одноразовый код");
  await input.fill("bad");
  await input.press("Enter");
  await visible(/Проверьте 12 символов/);
  await input.fill("ABCD" + "2345" + "6789");
  await input.press("Enter");
  await visible(/Формат верный/);
  assert.equal(await input.count(), 0);
  assert.equal(requests.length, count);
  assert.ok(
    requests.every(
      ([method, target]) =>
        ["GET", "HEAD"].includes(method) &&
        [new URL(url).origin, point].includes(new URL(target).origin),
    ),
  );
  assert.equal(
    await page.evaluate(() => localStorage.length + sessionStorage.length),
    0,
  );
  assert.deepEqual(errors, []);
  console.log(
    "Установка OK · файлов с проверкой SHA-256",
    targets.length,
    "· три ширины, один HEAD, отказ связи, ввод кода без отправки",
  );
} finally {
  await browser.close();
}
