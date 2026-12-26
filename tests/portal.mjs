import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright-core";

const { origin, auth, sample } = JSON.parse(readFileSync(0, "utf8"));
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({
  locale: "ru-RU",
  viewport: { width: 1376, height: 900 },
});
const page = await context.newPage();
const issues = [];
page.on("pageerror", (error) => issues.push(error.name));
page.on("request", (request) => {
  if (new URL(request.url()).origin !== origin) issues.push("external");
});
page.setDefaultTimeout(7000);
const btn = (name) => page.getByRole("button", { name, exact: true });
const click = async (name) => btn(name).click();
const input = (name) => page.locator('[name="' + name + '"]');
const seen = async (name) =>
  page.getByText(name, { exact: true }).first().waitFor();
const view = async (width, height) => page.setViewportSize({ width, height });
async function capture(name) {
  const tooWide = await page.evaluate(
    () => document.documentElement.scrollWidth > innerWidth,
  );
  assert.ok(!tooWide, "Горизонтальная прокрутка " + name);
  assert.equal(await page.locator("output").count(), 0);
  assert.equal(
    await page
      .locator('input[type="password"]')
      .evaluateAll((list) => list.some((x) => x.value.length > 0)),
    false,
  );
  if (process.env.ND_CAPTURES)
    await page.screenshot({
      path: join(process.env.ND_CAPTURES, "portal-" + name + ".png"),
    });
}
async function login(role) {
  await seen("Вход в кабинет");
  const account = auth[role];
  for (const field of ["organization", "login", "credential", "otp"]) {
    if (account[field]) await input(field).fill(account[field]);
  }
  await input("credential").press("Enter");
  await btn("Выйти").waitFor();
}
async function logout() {
  await click("Выйти");
  await seen("Вход в кабинет");
  assert.equal(
    await page.evaluate(() => localStorage.length + sessionStorage.length),
    0,
  );
}
let step = "Вход";
try {
  await page.goto(origin + "/portal/");
  await seen("Вход в кабинет");
  await capture("login");
  await login("agent");
  await seen("Создайте первое обращение");
  step = "Создание карточки";
  await click("Новое обращение");
  await input("reference").fill("LAB-42");
  await input("line").fill("demo-42");
  await click("Создать заявку");
  await seen("Заявка LAB-42");
  await seen("Доступных отчётов нет");
  await click("Выдать код");
  await page.locator("output").waitFor();
  await click("Отозвать код");
  await seen("Код отозван.");
  await click("Выдать код");
  step = "Привязка";
  sample.code = await page.locator("output").innerText();
  const reply = await fetch(origin + "/api/v1/reports", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": sample.key,
      "X-ND-Client": "0.1.0",
    },
    body: JSON.stringify(sample),
  });
  assert.equal(reply.status, 200);
  await click("Обновить заявку");
  await seen("Наблюдения абонента");
  await page
    .getByText(/18 из 180/)
    .first()
    .waitFor();
  await page
    .getByText(/По кабелю связь стабильна/)
    .first()
    .waitFor();
  await capture("case");
  await view(390, 844);
  await capture("phone");
  await view(1376, 900);
  step = "Эскалация";
  const decision = page.getByRole("combobox", {
    name: "Действие",
    exact: true,
  });
  await decision.focus();
  await decision.selectOption("escalate");
  assert.equal(await decision.inputValue(), "escalate");
  await input("minutes").fill("7");
  await btn("Сохранить действие").focus();
  await page.keyboard.press("Enter");
  await seen("Ход обращения");
  await seen("Версия 2. Изменение сохранено.");
  await decision.selectOption("close");
  await input("minutes").fill("4");
  await input("line_result").selectOption("normal");
  await input("resolution").selectOption("router_moved");
  await click("Сохранить действие");
  await click("Подтвердить завершение");
  await seen("Закрыта");
  assert.equal(await btn("Выдать код").count(), 0);
  await logout();
  step = "Сеть";
  await login("engineer");
  await seen("Совпадения по времени");
  await btn("Связать обращения").first().click();
  await seen("Инцидент связан с затронутыми обращениями.");
  await seen("Ждём повторных замеров");
  await capture("network");
  await logout();
  step = "Качество";
  await login("supervisor");
  await seen("Активные линии");
  await seen("Вне пилота");
  await capture("quality");
  await view(390, 844);
  await capture("quality-phone");
  await view(1376, 900);
  await logout();
  step = "Настройки";
  await login("admin");
  await input("report_days").fill("10");
  await click("Сохранить параметры");
  await click("Применить изменения");
  await seen("Настройки организации сохранены.");
  await capture("admin");
  await logout();
  assert.deepEqual(issues, []);
  console.log(
    "Кабинет OK · 4 роли, 2 ширины, вход, отчёт, эскалация, закрытие, инцидент и срок хранения",
  );
} catch (error) {
  console.error(
    "Этап",
    step,
    error.name,
    String(error.message).split("\n")[0].slice(0, 115),
  );
  console.error(
    "Заголовки",
    await page.locator("h1,h2,[role=alert]").allTextContents(),
  );
  process.exitCode = 1;
} finally {
  await browser.close();
}
