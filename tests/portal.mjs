import assert from "node:assert/strict";
import { publish } from "./templates.mjs";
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
const probes = [];
page.on("request", (request) => {
  if (new URL(request.url()).origin === origin) return;
  if (
    ["http://localhost:8711/v1/ping", "http://127.0.0.1:8712/v1/ping"].includes(
      request.url(),
    ) &&
    request.method() === "HEAD" &&
    !request.headers().authorization &&
    !request.headers().cookie &&
    !request.headers().referer
  ) {
    probes.push(request.url());
  } else issues.push("external");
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
  const monthReply = page.waitForResponse((r) =>
    r.url().includes("/api/v1/quality/monthly?"),
  );
  await login("supervisor");
  await seen("Активные линии");
  await seen("Вне пилота");
  const monthly = await (await monthReply).json();
  const csv = async (period) => {
    const download = page.waitForEvent("download");
    await click("Скачать CSV");
    const file = await download;
    assert.equal(file.suggestedFilename(), "netdoctor-" + period + ".csv");
    const content = readFileSync(await file.path(), "utf8");
    assert.equal(content.charCodeAt(0), 0xfeff);
    for (const line of content.slice(1).trimEnd().split("\r\n")) {
      assert.equal(line.split('";"').length, 6);
      assert.ok(!/(?:^|;)"[=+@]/.test(line));
    }
    for (const secret of [
      auth.supervisor.credential,
      auth.supervisor.login,
      "LAB-42",
      "demo-42",
    ])
      if (secret) assert.ok(!content.includes(secret));
    return content;
  };
  const month = monthly.period.slice(0, 7);
  const statement = await csv(month);
  assert.ok(
    statement.includes('"Итого";"' + monthly.invoice.total_minor_exact + '"'),
  );
  assert.ok(statement.includes('"Повторы за семь дней";"";"%"'));
  assert.ok(statement.includes('"Вне пилота";"Решено";"4"'));
  await view(1376, 1100);
  await capture("quality");
  await view(390, 844);
  await capture("quality-phone");
  await view(1100, 790);
  await page.emulateMedia({ media: "print" });
  assert.ok(!(await page.locator(".identity").isVisible()));
  assert.ok(!(await btn("Скачать CSV").isVisible()));
  const printed = await page.pdf({ preferCSSPageSize: true });
  assert.equal(printed.slice(0, 4).toString(), "%PDF");
  assert.equal(
    printed.toString("latin1").match(/\/Type\s*\/Page\b/g)?.length,
    1,
  );
  await capture("quality-print");
  await page.emulateMedia({ media: "screen" });
  const period = page.locator('input[type="month"]');
  await period.fill("2020-07");
  await seen("За этот месяц обращений нет.");
  const empty = await csv("2020-07");
  assert.ok(empty.includes('"Итого";"0";') && !empty.includes('"Вне пилота"'));
  await page.route(
    "**/api/v1/quality/monthly?*",
    async (route) => {
      const high = structuredClone(monthly);
      Object.assign(high.invoice, {
        active: 10000001,
        cap: 10000000,
        billable: 10000000,
        line_minor: 1000000000,
        setup_minor: 1,
        total_minor_exact: "10000000000000001",
        total_minor: 1e16,
      });
      high.groups[0].cost_minor_exact = "10000000000000003";
      await route.fulfill({ json: high });
    },
    { times: 1 },
  );
  await period.fill(month);
  await seen("Вне пилота");
  assert.equal(
    (await page.locator(".monthly-total strong").first().innerText()).replace(
      /\s/g,
      "",
    ),
    "10000000000000001",
  );
  const high = await csv(month);
  assert.ok(high.includes('"Итого";"10000000000000001";'));
  assert.ok(high.includes('"Всего затрат";"10000000000000003";'));
  await view(1376, 900);
  await logout();
  step = "Настройки";
  await login("admin");
  await seen("Проверка запуска");
  assert.equal(probes.length, 0);
  await click("Проверить оба узла");
  await page.getByText(/Обе точки подтверждены/).waitFor();
  assert.equal(probes.length, 2);
  assert.equal(new Set(probes).size, 2);
  const reportDownload = page.waitForEvent("download");
  await click("Скачать проверку");
  const receipt = await reportDownload;
  assert.equal(receipt.suggestedFilename(), "netdoctor-readiness.json");
  const recorded = JSON.parse(readFileSync(await receipt.path(), "utf8"));
  assert.equal(recorded.format, "readiness.v1");
  assert.equal(recorded.kind, "local");
  assert.equal(recorded.steps.length, 8);
  assert.ok(recorded.steps.find((s) => s.title === "Первый отчёт").passed);
  assert.equal(
    recorded.steps.find((s) => s.title === "Установщики").passed,
    false,
  );
  assert.ok(!JSON.stringify(recorded).includes("127.0.0.1"));
  assert.ok(!JSON.stringify(recorded).includes(auth.admin.credential));
  await view(1376, 1340);
  await page.evaluate(() => window.scrollTo(0, 0));
  const address = page.locator(".launch-address");
  assert.ok(
    await address.evaluate((panel) => {
      const channels = (color) => color.match(/\d+/g).slice(0, 3).map(Number);
      const bg = channels(getComputedStyle(panel).backgroundColor);
      return [...panel.querySelectorAll("p, h2, small, a")].every((item) =>
        channels(getComputedStyle(item).color).every((n, i) => n - bg[i] > 80),
      );
    }),
  );
  await capture("launch");
  await view(386, 844);
  await capture("launch-phone");
  await view(1376, 900);
  await click("Настроить — Сайт и контакты");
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
  const before = page.waitForEvent("download");
  await click("Скачать шаблон");
  const template = JSON.parse(
    readFileSync(await (await before).path(), "utf8"),
  );
  assert.equal(template.format, "policy.v1");
  assert.deepEqual(Object.keys(template).sort(), [
    "format",
    "grant_seconds",
    "line_minor",
    "minute_minor",
    "monthly_cap",
    "report_days",
    "setup_minor",
    "visit_minor",
  ]);
  const templateFile = (policy) =>
    input("policy_file").setInputFiles({
      name: "policy.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(policy)),
    });
  const invalidTemplate = () =>
    page.getByText(/Не удалось прочитать шаблон/).waitFor();
  const versionList = await input("versions").inputValue();
  const pilot = await input("pilot").isChecked();
  const policyWrites = [];
  page.on("request", (r) => {
    if (r.method() === "PUT" && r.url().endsWith("/settings"))
      policyWrites.push(r.postDataJSON());
  });
  for (const alterations of [
    { integration: true },
    { nodes: [] },
    { report_days: 0 },
    { visit_minor: 1.5 },
    { line_minor: "0" },
    { format: "policy.v2" },
    { format: "a".repeat(4097) },
  ]) {
    await templateFile({ ...template, report_days: 3, ...alterations });
    await invalidTemplate();
    assert.equal(
      await input("report_days").inputValue(),
      String(template.report_days),
    );
  }
  await templateFile({
    ...template,
    monthly_cap: 10000000,
    line_minor: 1000000000,
    setup_minor: 1,
    report_days: 1,
  });
  await seen(
    "Семь значений загружены в черновик. Сверьте изменения перед сохранением.",
  );
  await input("sample_lines").fill("10000005");
  const estimate = async () =>
    (await page.locator(".estimate-bill strong").textContent()).replace(
      /\s/g,
      "",
    );
  assert.equal(await estimate(), "10000000000000001");
  await input("sample_lines").fill("0");
  assert.equal(await estimate(), "0");
  assert.equal(await input("versions").inputValue(), versionList);
  assert.equal(await input("pilot").isChecked(), pilot);
  await click("Сохранить параметры");
  await page.getByText(/Сокращение срока хранения/).waitFor();
  await input("report_days").fill("9");
  assert.equal(await btn("Применить изменения").count(), 0);
  await input("versions").fill("0.2.0,0.2.0");
  await click("Сохранить параметры");
  await page.getByText(/Укажите до 20 разных версий/).waitFor();
  await input("versions").fill(versionList);
  await input("sample_lines").fill("100");
  await templateFile({ ...template, report_days: 10 });
  await seen(
    "Семь значений загружены в черновик. Сверьте изменения перед сохранением.",
  );
  assert.equal(policyWrites.length, 0);
  await click("Сохранить параметры");
  await page.getByText(/Сокращение срока хранения/).waitFor();
  await click("Применить изменения");
  await seen("Настройки организации сохранены.");
  assert.equal(
    await page.getByRole("heading", { name: "Параметры организации" }).count(),
    1,
  );
  assert.equal(await btn("Применить изменения").count(), 0);
  assert.equal(policyWrites.length, 1);
  assert.equal(policyWrites[0].report_days, 10);
  assert.equal(policyWrites[0].line_minor, template.line_minor);
  await page.evaluate(() => window.scrollTo(0, 0));
  await view(1376, 1350);
  await capture("admin");
  await view(375, 812);
  await capture("rules-phone");
  await view(1376, 900);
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
  await click("Обновить настройки");
  await page
    .locator(".staff-row summary")
    .getByText("new-agent", { exact: true })
    .waitFor();
  step = "Журнал и отзыв доступа";
  await click("Журнал");
  await seen("Журнал действий");
  await seen("Завершена регистрация");
  await page.evaluate(() => window.scrollTo(0, 0));
  await view(1376, 1100);
  await capture("activity");
  await view(375, 812);
  await capture("activity-phone");
  await view(1376, 900);
  await page
    .locator('select[name="activity-category"]')
    .selectOption("settings");
  await click("Показать");
  await seen("Сохранён профиль компании");
  await page
    .locator('select[name="activity-category"]')
    .selectOption("sessions");
  await page.locator('select[name="activity-login"]').selectOption("new-agent");
  await click("Показать");
  await seen("new-agent · Текущее состояние");
  await click("Завершить сеансы");
  await click("Отмена");
  await click("Завершить сеансы");
  await click("Подтвердить выход");
  await seen("new-agent · Завершено сеансов 1.");
  await seen("Сеансы завершены администратором");
  await seen("Активных сеансов нет.");
  await guest.getByRole("button", { name: "Обновить список" }).click();
  await guest.getByText("Вход в кабинет", { exact: true }).waitFor();
  await guest.close();
  await click("Запуск");
  await seen("Проверка запуска");
  await seen("Профиль опубликован, указан способ связи с поддержкой.");
  await page.getByText(/Сохранено. Срок кода/).waitFor();
  await seen("Код аутентификатора нужен всем сотрудникам.");
  step = "Сквозной импорт из конструктора";
  await publish({ browser, page, click, seen, view, btn, input, capture });
  await logout();
  await capture("company-login");
  await page.goto(origin + "/install/");
  await seen("Северная связь");
  await seen("Каждый день с 08:00 до 22:00");
  await seen("После установки");
  await btn("Скопировать адрес").waitFor();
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
