import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright-core";

const { origin, auth } = JSON.parse(readFileSync(0, "utf8"));
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({
  locale: "ru-RU",
  viewport: { width: 1376, height: 1200 },
});
const issues = [];
page.on("pageerror", (error) => issues.push(error.name));
page.on("request", (r) => {
  if (new URL(r.url()).origin !== origin) issues.push("external");
});
page.setDefaultTimeout(7500);
const input = (name) => page.locator('[name="' + name + '"]');
const click = (name) => page.getByRole("button", { name, exact: true }).click();
const seen = (text) => page.getByText(text, { exact: true }).first().waitFor();
const compact = (text) => text.replace(/\s/g, "");
async function login(role) {
  await seen("Вход в кабинет");
  await page.waitForFunction(
    () => document.querySelector('[name="organization"]')?.readOnly,
  );
  for (const field of ["login", "credential", "otp"])
    await input(field).fill(auth[role][field]);
  await input("credential").press("Enter");
  await page.getByRole("button", { name: "Выйти" }).waitFor();
}
async function capture(name) {
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  assert.equal(await page.locator("output").count(), 0);
  if (process.env.ND_CAPTURES)
    await page.screenshot({
      path: join(process.env.ND_CAPTURES, "portal-" + name + ".png"),
    });
}
async function template(value) {
  await input("policy_file").setInputFiles({
    name: "policy.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(value)),
  });
}
let stage = "Правила";
try {
  await page.goto(origin + "/portal/");
  await login("admin");
  await click("Правила и тарифы");
  await input("unit-code").fill("ndt");
  await input("unit-digits").selectOption("3");
  assert.equal(
    compact(await page.locator(".money-example strong").innerText()),
    "12345→12,345NDT",
  );
  await input("unit-digits").selectOption("0");
  assert.equal(
    compact(await page.locator(".money-example strong").innerText()),
    "12345→12345NDT",
  );
  await input("unit-digits").selectOption("2");
  await click("Проверить единицу");
  await input("unit-repeat").fill("NOT");
  await input("unit-history").check();
  await click("Закрепить единицу");
  assert.equal(await input("unit-repeat").count(), 1);
  await click("Исправить");
  await click("Проверить единицу");
  await input("unit-repeat").fill("NDT");
  await input("unit-history").check();
  await click("Закрепить единицу");
  await seen("Единица сохранена. Суммы не изменились.");
  assert.equal(await input("unit-repeat").count(), 0);
  stage = "Шаблон и точность";
  const download = page.waitForEvent("download");
  await click("Скачать шаблон");
  const policy = JSON.parse(
    readFileSync(await (await download).path(), "utf8"),
  );
  assert.equal(policy.format, "policy.v2");
  assert.deepEqual(policy.unit, { code: "NDT", digits: 2 });
  const { unit, ...other } = policy;
  for (const value of [
    { ...other, format: "policy.v1" },
    { ...other, unit: { ...unit, digits: 3 } },
    { ...other, unit: { ...unit, code: "XXX" } },
    { ...other, unit: { ...unit, key: "x" } },
  ]) {
    await template({ ...value, report_days: 3 });
    await page.getByText(/Не удалось прочитать шаблон/).waitFor();
    assert.equal(
      await input("report_days").inputValue(),
      String(policy.report_days),
    );
  }
  await template({
    ...policy,
    monthly_cap: 10000000,
    line_minor: 1000000000,
    setup_minor: 1,
  });
  await seen(
    "Семь значений загружены в черновик. Сверьте изменения перед сохранением.",
  );
  await input("sample_lines").fill("10000000");
  assert.equal(
    compact(await page.locator(".estimate-bill strong").innerText()),
    "100000000000000,01NDT",
  );
  await page.setViewportSize({ width: 375, height: 844 });
  await capture("rates-phone");
  await page.setViewportSize({ width: 1376, height: 1200 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await capture("rates");
  await template({ ...policy, line_minor: 126 });
  await page.waitForFunction(
    () => document.querySelector('[name="line_minor"]').value === "126",
  );
  await input("sample_lines").fill("100");
  await click("Сохранить параметры");
  await click("Применить изменения");
  await seen("Настройки организации сохранены.");
  await page.waitForFunction(
    () =>
      document.querySelector(".money-current strong")?.textContent === "NDT",
  );
  await page.evaluate(() => window.scrollTo(0, 0));
  await capture("currency");
  await click("Выйти");
  stage = "Месячный отчёт";
  const monthResponse = page.waitForResponse((r) =>
    r.url().includes("/api/v1/quality/monthly?"),
  );
  await login("supervisor");
  await seen("Вне пилота");
  const month = await (await monthResponse).json();
  const raw = BigInt(month.invoice.total_minor_exact);
  assert.equal(month.invoice.line_minor, 125);
  await page
    .locator(".monthly-total small")
    .filter({ hasText: "NDT" })
    .first()
    .waitFor();
  assert.equal(
    compact(await page.locator(".monthly-total strong").first().innerText()),
    String(raw / 100n) + "," + (raw % 100n).toString().padStart(2, "0"),
  );
  const csv = page.waitForEvent("download");
  await click("Скачать CSV");
  const content = readFileSync(await (await csv).path(), "utf8");
  assert.ok(content.includes('"Итого";"' + raw + '";"NDT × 0,01"'));
  await capture("unit-quality");
  await click("Выйти");
  stage = "Расходы оператора";
  await login("agent");
  await click("Новое обращение");
  await input("reference").fill("UNIT-31");
  await input("line").fill("unit-lab-31");
  await click("Создать заявку");
  await seen("Заявка UNIT-31");
  await page.getByText("Дополнительные расходы", { exact: true }).click();
  await input("infra").fill("5681");
  await input("install").fill("1001");
  await seen("56,81 NDT");
  await seen("10,01 NDT");
  await click("Выйти");
  assert.deepEqual(issues, []);
  console.log(
    "Единица расчёта · персонал, шаблоны, точная сумма, CSV и сводка подтверждены",
  );
} catch (error) {
  console.error(
    stage,
    error.name,
    String(error.message).split("\n")[0].slice(0, 140),
  );
  process.exitCode = 1;
} finally {
  await browser.close();
}
