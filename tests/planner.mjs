import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { createHash } from "node:crypto";
import { chromium } from "playwright-core";

const { file, deployment, page: html } = JSON.parse(readFileSync(0, "utf8"));
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({ locale: "ru-RU", acceptDownloads: true });
const issues = [];
page.setDefaultTimeout(7500);
page.on("pageerror", (error) => issues.push(error.name));
page.on("request", (r) => {
  if (!r.url().startsWith("file:")) issues.push(new URL(r.url()).protocol);
});
page.on("console", (event) => {
  if (event.type() === "error") issues.push(event.text().slice(0, 120));
});
page.on("dialog", (dialog) => dialog.accept());
await page.context().setOffline(true);
const button = (name) => page.getByRole("button", { name, exact: true });
const click = (name) => button(name).click();
const fill = (key, value) => page.locator('[name="' + key + '"]').fill(value);
const visible = (text) => page.getByText(text).first().waitFor();
const upload = (id, content) =>
  page.locator("#upload-" + id).setInputFiles({
    name: "config.json",
    mimeType: "application/json",
    buffer: Buffer.from(content),
  });
async function shot(name, width, height) {
  await page.setViewportSize({ width, height });
  await page.evaluate(async () => {
    await document.fonts.ready;
    await new Promise((done) =>
      requestAnimationFrame(() => requestAnimationFrame(done)),
    );
  });
  assert.deepEqual(await page.evaluate(() => [innerWidth, innerHeight]), [
    width,
    height,
  ]);
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  if (process.env.ND_CAPTURES)
    await page.screenshot({
      path: join(process.env.ND_CAPTURES, name + ".png"),
      fullPage: true,
    });
}
async function download() {
  const next = page.waitForEvent("download");
  await click("Сохранить план");
  const saved = await next;
  assert.equal(saved.suggestedFilename(), "plan.json");
  const content = readFileSync(await saved.path(), "utf8");
  await saved.delete();
  return content;
}
try {
  await page.goto(pathToFileURL(resolve(html)).href);
  await click("Далее");
  await visible(/От 2 до 40 знаков/);
  await click("Заполнить пример");
  await click("Далее");
  await visible(/Откройте servers.json/);
  const source = readFileSync(file);
  const digest = createHash("sha256").update(source).digest("hex");
  await page.locator("#upload-kit").setInputFiles(file);
  await visible(digest);
  await shot("planner", 1376, 1040);
  await upload("kit", JSON.stringify({ ...JSON.parse(source), unknown: true }));
  await visible(/Не удалось прочитать опись/);
  assert.equal(await page.getByText(digest).count(), 0);
  await page.locator("#upload-kit").setInputFiles(file);
  await visible(digest);
  await click("Далее");
  await fill("service", "http://care.example.org");
  await fill("alpha", "B.EXAMPLE.ORG/");
  await fill("west", "2001:db8:0:0::1");
  await click("Далее");
  await visible(/Домен без пути/);
  await visible(/свой домен/);
  await visible(/разные адреса/);
  await fill("service", "HTTPS://CARE.EXAMPLE.ORG/");
  await fill("alpha", "a.example.org");
  await fill("west", "2001:db8::2");
  await shot("planner-phone", 390, 840);
  await click("Далее");
  await fill("worker", "nd_owner");
  await fill("port", "65536");
  await fill("uid", "0");
  await click("Далее");
  await visible(/Порт от 1/);
  await visible(/Роль занята/);
  await visible(/Целое число/);
  assert.equal(await page.evaluate(() => document.activeElement?.id), "p-port");
  await fill("worker", "nd_worker");
  assert.equal(await page.locator("#p-worker").inputValue(), "nd_worker");
  await fill("port", "5432");
  await fill("uid", "10001");
  await shot("planner-db", 768, 1024);
  assert.deepEqual(
    await page
      .locator('input[aria-invalid="true"]')
      .evaluateAll((fields) => fields.map((field) => field.name)),
    [],
  );
  await click("Далее");
  await visible("Проверьте параметры");
  await shot("planner-review", 1376, 1040);
  const pdf = await page.pdf({
    preferCSSPageSize: true,
    printBackground: true,
  });
  assert.equal(
    (pdf.toString("latin1").match(/\/Type\s*\/Page\b/g) ?? []).length,
    1,
  );
  const first = await download();
  await click("Очистить форму");
  await upload("plan", first);
  await visible(/План открыт/);
  await page.locator("#upload-kit").setInputFiles(file);
  await visible(digest);
  await click("Проверка");
  await visible(/Идентификаторы прежней/);
  await click("Установка");
  await fill("administrator", "staff");
  await click("Рабочая среда");
  const alternate = JSON.parse(source);
  alternate.images.application = createHash("sha256")
    .update("x1")
    .digest("hex");
  await upload("kit", JSON.stringify(alternate));
  await page.getByText(digest).waitFor({ state: "detached" });
  await click("Проверка");
  await visible(/Открыта другая сборка/);
  await visible(/отдельная установка/);
  assert.ok(await button("Сохранить план").isDisabled());
  await click("Установка");
  await page.locator("#upload-kit").setInputFiles(file);
  await visible(digest);
  await click("Проверка");
  await page.getByRole("checkbox").check();
  const second = await download();
  await upload("plan", JSON.stringify({ ...deployment, unknown: true }));
  await visible(/Не удалось открыть план/);
  assert.ok(await page.getByText("staff", { exact: true }).isVisible());
  await upload("plan", JSON.stringify(deployment));
  await visible(/План открыт/);
  await fill("application", "registry.example.org/image:latest");
  await click("Далее");
  await visible(/Укажите адрес реестра/);
  await fill("application", deployment.application);
  await click("Проверка");
  await visible("Проверьте параметры");
  await shot("planner-registry", 320, 730);
  const third = await download();
  await page.reload();
  await visible("Компания и среда");
  assert.equal(await page.locator('[name="organization"]').inputValue(), "");
  assert.equal(
    await page.evaluate(() => localStorage.length + sessionStorage.length),
    0,
  );
  assert.deepEqual(issues, []);
  process.stdout.write(JSON.stringify([first, second, third]));
} catch (error) {
  console.error(
    "Этап",
    await page.locator('button[aria-current="step"]').allTextContents(),
  );
  console.error(
    "Ошибки полей",
    await page.locator('input[aria-invalid="true"]').count(),
  );
  console.error("Ошибки браузера", issues.length);
  throw error;
} finally {
  await browser.close();
}
