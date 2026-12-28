import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { resolve, join } from "node:path";
import { pathToFileURL } from "node:url";
import { chromium } from "playwright-core";
import { makeLogo } from "./logo.mjs";

export async function design(browser, publish) {
  const page = await browser.newPage({
    viewport: { width: 1376, height: 1050 },
    locale: "ru-RU",
  });
  const problems = [];
  page.setDefaultTimeout(6000);
  page.on("pageerror", (error) => problems.push(error.name));
  page.on("console", (event) => {
    if (event.type() === "error") problems.push(event.text().slice(0, 100));
  });
  page.on("request", (r) => {
    if (!r.url().startsWith("file:")) problems.push(new URL(r.url()).protocol);
  });
  await page.context().setOffline(true);
  const field = (name) => page.locator('[name="' + name + '"]');
  const button = (name) => page.getByRole("button", { name, exact: true });
  async function capture(name, width = 1376, height = 1050) {
    await page.setViewportSize({ width, height });
    await page.evaluate(() => document.fonts.ready);
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      "Граница экрана " + name,
    );
    if (process.env.ND_CAPTURES)
      await page.screenshot({
        path: join(process.env.ND_CAPTURES, "studio-" + name + ".png"),
        fullPage: true,
      });
  }
  async function download() {
    const start = page.waitForEvent("download");
    await button("Сохранить шаблон").click();
    const file = await start;
    assert.equal(file.suggestedFilename(), "netdoctor-setup.json");
    return JSON.parse(await readFile(await file.path(), "utf8"));
  }
  const open = (data) =>
    field("template").setInputFiles({
      name: "example.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(data)),
    });
  const price = (name, value) => field(name).fill(value);
  try {
    await page.goto(pathToFileURL(resolve("dist/studio/NetDoctor.html")).href);
    assert.deepEqual(problems, []);
    await button("Далее").click();
    await page.getByText(/Введите название/).waitFor();
    await field("name").fill("Пример сети");
    assert.equal(await field("initials").inputValue(), "ПС");
    await button("Заполнить пример").click();
    await button("Заменить").click();
    assert.equal(await field("name").inputValue(), "Пробная сеть");
    await capture("brand");
    await capture("phone", 360, 780);
    await capture("tablet", 880, 820);
    await page.setViewportSize({ width: 1376, height: 1050 });
    await field("name").fill("Северная связь");
    await field("initials").fill("сс");
    await field("support_url").fill("file:///private");
    await button("Далее").click();
    await page.getByText(/укажите HTTPS-страницу/).waitFor();
    await field("support_url").fill("https://support.example.org/help");
    await button("Зелёный").click();
    await button("Сбросить").click();
    await button("Отмена").click();
    assert.equal(await field("name").inputValue(), "Северная связь");
    await field("logo").setInputFiles(await makeLogo(page));
    await button("Убрать логотип").waitFor();
    await button("Далее").click();
    await page.getByText("10 375", { exact: true }).waitFor();
    await price("report_days", "8");
    await button("Далее").click();
    const template = await download();
    assert.equal(template.profile.name, "Северная связь");
    assert.equal(template.profile.initials, "СС");
    assert.equal(template.profile.logo.length, 49152);
    const pixels = Buffer.from(template.profile.logo, "base64");
    const alpha = (y) => pixels[4 * (y * 96 + 48) + 3];
    assert.deepEqual([alpha(0), alpha(48), alpha(95)], [0, 255, 0]);
    assert.equal(template.terms.line_minor, 125);
    assert.equal(template.unit, null);
    assert.deepEqual(Object.keys(template).sort(), [
      "format",
      "profile",
      "terms",
      "unit",
    ]);
    if (publish) await publish(template);
    await open({ ...template, endpoint: "unexpected" });
    await page.getByText(/Выберите шаблон/).waitFor();
    await open({
      ...template,
      terms: { ...template.terms, integration: true },
    });
    await page.getByText(/Выберите шаблон/).waitFor();
    await open(template);
    await button("Убрать логотип").click();
    await button("Далее").click();
    assert.ok(await field("use_currency").isDisabled());
    await button("Сменить единицу").click();
    await button("Очистить ставки").click();
    await field("use_currency").check();
    await field("code").fill("ndt");
    await price("line_minor", "0,125");
    await button("Далее").click();
    await page.getByText(/до 2 знаков/).waitFor();
    await price("line_minor", "12,50");
    await price("setup_minor", "350,12");
    await price("minute_minor", "2.30");
    await price("visit_minor", "120");
    await price("monthly_cap", "75");
    await page.getByText("1 287,62 NDT", { exact: true }).waitFor();
    await capture("prices");
    await button("Далее").click();
    await capture("summary");
    await capture("summary-phone", 375, 805);
    await page.setViewportSize({ width: 1376, height: 1050 });
    const pdf = await page.pdf({
      preferCSSPageSize: true,
      printBackground: true,
    });
    assert.equal(pdf.toString("latin1").match(/\/Type\s*\/Page\b/g)?.length, 1);
    const priced = await download();
    assert.equal(priced.terms.line_minor, 1250);
    assert.equal(priced.terms.setup_minor, 35012);
    assert.deepEqual(priced.unit, { code: "NDT", digits: 2 });
    await open(priced);
    await field("name").waitFor();
    await button("Условия").click();
    assert.equal(await field("line_minor").inputValue(), "12,50");
    assert.equal(await field("setup_minor").inputValue(), "350,12");
    assert.deepEqual(problems, []);
    assert.ok(
      await page.evaluate(
        () => localStorage.length === 0 && sessionStorage.length === 0,
      ),
    );
    console.log(
      "Автономный конструктор · 3 ширины, без сети, логотип, проверка полей, две единицы, точный итог, A4 и повторный импорт",
    );
  } finally {
    await page.close();
  }
}
if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(process.argv[1]).href
) {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  try {
    await design(browser);
  } finally {
    await browser.close();
  }
}
