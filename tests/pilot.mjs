import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve, join } from "node:path";
import { pathToFileURL } from "node:url";
import { chromium } from "playwright-core";
import { decode } from "../web/pilot/math.ts";
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({ locale: "ru-RU", acceptDownloads: true });
const issues = [];
page.on("request", (r) => {
  if (!r.url().startsWith("file:")) issues.push(new URL(r.url()).protocol);
});
page.on("pageerror", (e) => issues.push(e.name));
page.on("console", (e) => {
  if (e.type() === "error") issues.push(e.text().slice(0, 120));
});
page.on("dialog", (d) => d.accept());
page.setDefaultTimeout(7500);
const btn = (name) => page.getByRole("button", { name, exact: true });
const click = (name) => btn(name).click();
const input = (name) => page.locator('[name="' + name + '"]');
const seen = (text) => page.getByText(text).first().waitFor();
const metric = async (key) =>
  (await page.locator('[data-metric="' + key + '"]').innerText()).replace(
    /\s/g,
    "",
  );
async function shot(name, width, height) {
  await page.setViewportSize({ width, height });
  await page.evaluate(() => document.fonts.ready);
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  if (process.env.ND_CAPTURES)
    await page.screenshot({
      path: join(process.env.ND_CAPTURES, "pilot-" + name + ".png"),
      fullPage: true,
    });
}
async function upload(item, id = "report") {
  const data = Buffer.from(
    typeof item === "string" ? item : JSON.stringify(item),
  );
  await page.locator("#open-" + id).setInputFiles({
    name: "numbers.json",
    mimeType: "application/json",
    buffer: data,
  });
}
const offer = {
  format: "setup.v1",
  unit: { code: "RUB", digits: 2 },
  profile: {
    format: "profile.v1",
    name: "Пробная сеть",
    initials: "ПС",
    palette: "teal",
    greeting: "Сравните замеры до и после.",
    hours: "По будням",
    support_url: "https://support.example.org/help",
    phone: "",
    logo: null,
  },
  terms: {
    grant_seconds: 60,
    report_days: 7,
    monthly_cap: 75,
    line_minor: 125,
    setup_minor: 1000,
    minute_minor: 350,
    visit_minor: 5000,
  },
};
async function printOne() {
  const pdf = await page.pdf({
    preferCSSPageSize: true,
    printBackground: true,
  });
  assert.equal(
    (pdf.toString("latin1").match(/\/Type\s*\/Page\b/g) ?? []).length,
    1,
  );
}
try {
  await page.context().setOffline(true);
  await page.goto(pathToFileURL(resolve("dist/pilot/NetDoctor.html")).href);
  await seen("Учебный пример");
  assert.equal(await metric("saving"), "15%");
  assert.equal(await metric("delta"), "−1,5п.п.");
  assert.equal(await metric("room"), "14400,00RUB");
  await shot("desktop", 1376, 1100);
  await printOne();
  await shot("tablet", 768, 1024);
  await shot("phone", 390, 840);
  await shot("small", 320, 720);
  await input("assisted-repeats").fill("481");
  await seen("Повторов больше");
  assert.ok(await btn("Сохранить").isDisabled());
  assert.equal(await page.locator("[data-metric]").count(), 0);
  await click("К полю");
  assert.equal(
    await page.evaluate(() => document.activeElement?.name),
    "assisted-repeats",
  );
  await input("assisted-repeats").fill("47");
  await seen("Есть рост");
  await input("assisted-mature").fill("475");
  await seen("Ещё не закончилась");
  await input("extra").fill("24000,01");
  assert.equal(await metric("saving"), "<10%");
  assert.equal(await metric("room"), "0,01RUB");
  await input("extra").fill("24000,001");
  await seen("Проверьте дополнительные расходы");
  await input("extra").fill("24000,00");
  assert.equal(await metric("room"), "0,00RUB");
  assert.equal(await metric("saving"), "10%");
  await page.getByText("Посчитать по тарифу компании").click();
  await upload({ ...offer, unit: null }, "fee");
  await seen("разные единицы");
  assert.ok(await btn("Подставить вместо доплаты").isDisabled());
  await upload(offer, "fee");
  await seen("RUB · шаг");
  await input("lines").fill("600");
  await page.locator('[type="checkbox"]').check();
  await seen("103,75 RUB");
  await click("Подставить вместо доплаты");
  assert.equal(await input("extra").inputValue(), "103,75");
  await shot("tariff", 1376, 1100);
  const event = page.waitForEvent("download");
  await click("Сохранить");
  const file = await event;
  assert.equal(file.suggestedFilename(), "netdoctor-scenario.json");
  const data = decode(readFileSync(await file.path(), "utf8"));
  assert.equal(data.extra, "10375");
  assert.equal(data.source, "scenario");
  assert.ok(!JSON.stringify(data).includes("support"));
  await file.delete();
  await click("С нуля");
  await seen("Ждём наблюдений");
  await upload(data);
  await seen("Есть рост");
  assert.equal(await input("extra").inputValue(), "103,75");
  const locked = {
    ...data,
    extra: "0",
    source: "monthly",
    month: "2026-03",
    instant: "2026-04-08T14:00:00.000Z",
  };
  await upload(locked);
  await seen("Срез из файла");
  assert.ok(await input("usual-cost").evaluate((e) => e.readOnly));
  assert.equal(await btn("Сохранить").count(), 0);
  await printOne();
  await shot("monthly", 1376, 1110);
  await upload({ ...locked, phone: "x" });
  await seen("Не удалось открыть срез");
  assert.equal(await input("usual-cost").inputValue(), "300000,00");
  await upload("X".repeat(8193));
  await seen("Не удалось открыть срез");
  await click("Изменить копию");
  assert.ok(await input("usual-cost").isEditable());
  await seen("Свой сценарий");
  await upload({ ...locked, source: "lab" });
  await seen("Учебный срез");
  await page.reload();
  await seen("Учебный пример");
  assert.equal(
    await page.evaluate(() => localStorage.length + sessionStorage.length),
    0,
  );
  assert.deepEqual(issues, []);
  console.log(
    "Пилот · 4 ширины, два A4, чтение сводки, отклонение лишних данных, тариф, контроль порога, отдельная копия, без сети",
  );
} finally {
  await browser.close();
}
