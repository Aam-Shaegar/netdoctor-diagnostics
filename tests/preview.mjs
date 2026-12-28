import assert from "node:assert/strict";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { chromium } from "playwright-core";
import { checkClock } from "./preview_clock.mjs";
import { pilotPortal } from "./pilot_portal.mjs";

const origin = "http://127.0.0.1:8710";
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({
  locale: "ru-RU",
  viewport: { width: 1376, height: 1040 },
});
const issues = [];
context.on("page", (p) =>
  p.on("pageerror", (error) => issues.push(error.name)),
);
context.on("request", (r) => {
  const url = new URL(r.url());
  if (url.protocol !== "file:" && url.origin !== origin)
    issues.push("unwanted_request");
});
context.setDefaultTimeout(7500);
const desk = await context.newPage();
const portal = await context.newPage();
const button = (name) => portal.getByRole("button", { name, exact: true });
const input = (name) => portal.locator('input[name="' + name + '"]');
const seen = (label) =>
  portal.getByText(label, { exact: true }).first().waitFor();
let step = "Панель";
let status = 0;
let auth = 0;
let fault = "none";
portal.on("response", (response) => {
  const { pathname } = new URL(response.url());
  status = response.status();
  if (pathname === "/api/v1/sessions") auth = status;
  if (status >= 400 && fault === "none") {
    const group = [
      "/api/v1/sessions",
      "/install/company.json",
      "/api/v1/company",
    ].includes(pathname)
      ? pathname
      : "other";
    fault = group + "." + status;
  }
});
async function take(source, name) {
  assert.ok(
    await source.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  if (process.env.ND_CAPTURES)
    await source.screenshot({
      path: join(process.env.ND_CAPTURES, "preview-" + name + ".png"),
    });
}

async function signIn(role) {
  step = "Вход " + role;
  await desk.bringToFront();
  await desk.locator('[data-role="' + role + '"]').click();
  await desk.waitForFunction(
    () =>
      document.getElementById("otp").value.length === 6 &&
      Date.now() % 30000 < 24000,
    undefined,
    { timeout: 11000 },
  );
  assert.equal(await desk.locator("#login").inputValue(), role);
  await desk.locator('[data-field="key"]').click();
  assert.ok(
    await desk.evaluate(
      () => globalThis.clip === document.getElementById("key").value,
    ),
  );
  await desk.locator('[data-field="otp"]').click();
  const code = await desk.evaluate(() => globalThis.clip);
  assert.ok(/^\d{6}$/.test(code));
  const key = await desk.locator("#key").inputValue();
  await portal.bringToFront();
  auth = 0;
  step = "Организация " + role;
  await portal.goto(origin + "/portal/");
  await portal.waitForFunction(
    () => document.querySelector('[name="organization"]')?.readOnly,
  );
  step = "Заполнение " + role;
  await input("login").fill(role);
  await input("credential").fill(key);
  await input("otp").fill(code);
  step = "Отправка " + role;
  await button("Войти").click();
  step = "Авторизация " + role;
  await button("Выйти").waitFor();
  step = "Маркер стенда " + role;
  await portal
    .locator(".role-pill")
    .filter({ hasText: "Учебный стенд" })
    .waitFor();
  step = "Кабинет " + role;
}
async function logout() {
  step = "Выход";
  await button("Выйти").click();
  await seen("Вход в кабинет");
}
try {
  step = "Смена кода";
  await checkClock(browser, process.argv[2]);
  step = "Панель";
  await desk.addInitScript(() =>
    Object.defineProperty(navigator, "clipboard", {
      value: {
        writeText: async (text) => {
          globalThis.clip = text;
        },
      },
    }),
  );
  await desk.bringToFront();
  await desk.goto(pathToFileURL(process.argv[2]).href);
  await desk.waitForFunction(
    () => document.getElementById("otp").value.length === 6,
  );
  assert.equal(
    await desk.locator("#portal").getAttribute("href"),
    origin + "/portal/",
  );
  assert.equal(await desk.locator("#key").getAttribute("type"), "password");
  assert.equal(await desk.locator("#otp").getAttribute("type"), "password");
  await take(desk, "desk");
  await desk.setViewportSize({ width: 375, height: 844 });
  await take(desk, "phone");
  await desk.setViewportSize({ width: 1376, height: 1040 });
  await signIn("admin");
  await seen("Проверка запуска");
  step = "Открытие профиля";
  await button("Профиль").click();
  await input("name").fill("Локальная сеть");
  step = "Предпросмотр профиля";
  await button("Проверить изменения").click();
  step = "Публикация профиля";
  await button("Опубликовать профиль").click();
  step = "Обновление профиля";
  await seen("Профиль опубликован. Проверьте страницу установки.");
  await logout();
  await signIn("agent");
  await portal.getByText("DEMO-401", { exact: true }).first().click();
  await seen("Заявка DEMO-401");
  await portal
    .getByText(/18 из 180/)
    .first()
    .waitFor();
  await portal
    .getByText(/По кабелю связь стабильна/)
    .first()
    .waitFor();
  await take(portal, "episode");
  await logout();
  await signIn("engineer");
  await seen("Совпадения по времени");
  await portal
    .getByRole("button", { name: "Связать обращения" })
    .first()
    .waitFor();
  await take(portal, "engineer");
  await logout();
  await signIn("supervisor");
  await seen("Вне пилота");
  await seen("Обычная помощь");
  await seen("С приложением");
  await seen("Линий к оплате");
  await take(portal, "quality");
  await pilotPortal(portal, null, true);
  await logout();
  assert.equal(issues.length, 0);
  console.log(
    "Панель локального показа · 4 роли, 2 ширины, вход, смена профиля, E8, совпадения и расчёт",
  );
} catch (error) {
  const kind = ["TimeoutError", "AssertionError", "TypeError"].includes(
    error.name,
  )
    ? error.name
    : "Error";
  const label =
    process.env.GITHUB_ACTIONS === "true"
      ? "::error title=Preview::"
      : "Сценарий демонстрации · ";
  console.error(
    label +
      step +
      " · " +
      kind +
      " · auth=" +
      auth +
      " status=" +
      status +
      " fault=" +
      fault +
      " issues=" +
      issues.length,
  );
  process.exitCode = 1;
} finally {
  await browser.close();
}
