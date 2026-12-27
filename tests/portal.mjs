import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { execFileSync } from "node:child_process";
import { chromium } from "playwright-core";

const { origin, auth, sample, epoch, python } = JSON.parse(
  readFileSync(0, "utf8"),
);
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
  await page.waitForFunction(
    () => document.querySelector('input[name="organization"]')?.readOnly,
  );
  assert.equal(await input("organization").inputValue(), account.organization);
  for (const field of ["login", "credential", "otp"]) {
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
  const notice = await context.request.get(
    origin + "/portal/ThirdPartyNotices.txt",
  );
  assert.ok((await notice.text()).includes("Kazuhiko Arase"));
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
  await seen("Оформление и контакты");
  const save = async () => {
    await click("Проверить изменения");
    await click("Опубликовать профиль");
    await seen("Профиль опубликован. Проверьте страницу установки.");
  };
  const upload = (obj) =>
    input("profile_file").setInputFiles({
      name: "company.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(obj)),
    });
  await upload({ format: "site.v1" });
  await page.getByText(/Нужен экспорт оформления/).waitFor();
  await input("name").fill("Северная связь");
  await input("initials").fill("сс");
  await input("greeting").fill(
    "Проверьте связь дома. Если понадобится помощь, передайте сводку нам по коду обращения.",
  );
  await input("hours").fill("Каждый день с 08:00 до 22:00");
  await input("support_url").fill("https://support.example.org/help");
  await page.getByRole("radio", { name: "Синий" }).check();
  const testLogo = await page.evaluate(() => {
    const c = document.createElement("canvas");
    c.width = c.height = 64;
    const context = c.getContext("2d");
    context.fillStyle = "#2358a9";
    context.fillRect(0, 0, 64, 64);
    context.fillStyle = "white";
    context.fillRect(16, 16, 32, 32);
    return c.toDataURL().split(",")[1];
  });
  await input("logo_file").setInputFiles({
    name: "badge.png",
    mimeType: "image/png",
    buffer: Buffer.from(testLogo, "base64"),
  });
  await seen("Заменить логотип");
  const file = page.waitForEvent("download");
  await click("Экспорт");
  const exported = JSON.parse(readFileSync(await (await file).path(), "utf8"));
  assert.equal(exported.logo.length, 49152);
  assert.deepEqual(Object.keys(exported).sort(), [
    "format",
    "greeting",
    "hours",
    "initials",
    "logo",
    "name",
    "palette",
    "phone",
    "support_url",
  ]);
  await click("Сбросить");
  await upload(exported);
  await page.getByText(/Файл загружен в черновик/).waitFor();
  await click("Вернуть инициалы");
  await save();
  await page.locator(".portal-head").getByText("Северная связь").waitFor();
  await page.evaluate(() => window.scrollTo(0, 0));
  await capture("company");
  await view(375, 812);
  await capture("company-phone");
  await view(1376, 900);
  await input("name").fill("Другой вариант");
  await save();
  await page.locator(".portal-head").getByText("Другой вариант").waitFor();
  await page.locator(".versions summary").click();
  await click("В черновик");
  assert.equal(await input("name").inputValue(), "Северная связь");
  await save();
  await page.locator(".portal-head").getByText("Северная связь").waitFor();
  await click("Правила и тарифы");
  await input("report_days").fill("10");
  await click("Сохранить параметры");
  await click("Применить изменения");
  await seen("Настройки организации сохранены.");
  assert.equal(
    await page.getByRole("heading", { name: "Параметры организации" }).count(),
    1,
  );
  assert.equal(await btn("Применить изменения").count(), 0);
  await capture("admin");
  step = "Настройка команды";
  await click("Команда");
  await seen("Пригласить сотрудника");
  await click("Обязать всех вводить код");
  await click("Применить правило");
  await seen("Требования ко входу изменены.");
  await page.evaluate(() => window.scrollTo(0, 0));
  await capture("team");
  await input("invite_login").fill("discard");
  await click("Создать приглашение");
  await seen("Одноразовое приглашение");
  await click("Отозвать");
  await seen("Приглашение отозвано.");
  await input("invite_login").fill("new-agent");
  await click("Создать приглашение");
  await seen("Одноразовое приглашение");
  const invitation = await page
    .getByLabel("код приглашения", { exact: true })
    .inputValue();
  await click("Скрыть код");
  step = "Активация";
  const guest = await browser.newPage({
    locale: "ru-RU",
    viewport: { width: 360, height: 800 },
  });
  guest.setDefaultTimeout(7500);
  guest.on("pageerror", (error) => issues.push(error.name));
  guest.on("request", (r) => {
    if (new URL(r.url()).origin !== origin || r.url().includes(invitation))
      issues.push("unsafe");
  });
  await guest.goto(origin + "/portal/");
  await guest.getByRole("button", { name: "Принять приглашение" }).click();
  await guest.waitForFunction(
    () => document.querySelector('input[name="organization"]')?.readOnly,
  );
  await guest.getByLabel("Код приглашения").fill(invitation);
  await guest.getByRole("button", { name: "Получить ключ" }).click();
  await guest.getByRole("img", { name: /QR-код/ }).waitFor();
  await guest.getByRole("button", { name: "Ввести секрет вручную" }).click();
  const factor = await guest
    .getByLabel("секрет второго фактора", { exact: true })
    .inputValue();
  const otp = execFileSync(
    python,
    [
      "-c",
      "import json,sys,pyotp; x=json.load(sys.stdin); print(pyotp.TOTP(x['factor']).at(x['epoch']))",
    ],
    { input: JSON.stringify({ factor, epoch }), encoding: "utf8" },
  ).trim();
  assert.ok(
    await guest.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await guest.getByLabel("Код второго фактора").fill(otp);
  await guest.locator('[name="saved"]').check();
  await guest.getByRole("button", { name: "Активировать и войти" }).click();
  await guest.getByText("Создайте первое обращение", { exact: true }).waitFor();
  assert.equal(
    await guest.evaluate(() => localStorage.length + sessionStorage.length),
    0,
  );
  await guest.getByRole("button", { name: "Выйти" }).click();
  await guest.close();
  await click("Обновить настройки");
  await page
    .locator(".staff-row summary")
    .getByText("new-agent", { exact: true })
    .waitFor();
  await logout();
  await capture("company-login");
  await page.goto(origin + "/install/");
  await seen("Северная связь");
  await seen("Каждый день с 08:00 до 22:00");
  assert.equal(await page.locator("html").getAttribute("data-palette"), "blue");
  await capture("company-install");
  await view(375, 812);
  await capture("company-install-phone");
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
