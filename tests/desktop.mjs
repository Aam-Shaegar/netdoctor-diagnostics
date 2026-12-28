import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { chromium } from "playwright-core";

const database = await mkdtemp(join(tmpdir(), "nd-e2e-"));
const binary = join(
  process.env.CARGO_TARGET_DIR ?? "target",
  process.env.ND_PROFILE ?? "debug",
  process.platform === "win32" ? "netdoctor.exe" : "netdoctor",
);
const launch = () =>
  spawn(binary, ["stdio"], {
    env: { ...process.env, ND_LOCAL_DIR: database },
    stdio: ["pipe", "pipe", "inherit"],
  });
const app = launch();
const finished = once(app, "close");
const firstMeasurement = Promise.withResolvers();
const lines = createInterface({ input: app.stdout })[Symbol.asyncIterator]();
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({
  viewport: { width: 1190, height: 814 },
  locale: "ru-RU",
});
const page = await context.newPage();
const outside = [];
const errors = [];
const commands = [];
let last = Promise.resolve();
let stressProfile = false;
const screenshot = async (name) => {
  if (process.env.ND_CAPTURES)
    await page.screenshot({
      path: join(process.env.ND_CAPTURES, name + ".png"),
      fullPage: true,
    });
};
page.on("pageerror", (error) => errors.push(String(error)));
page.setDefaultTimeout(7500);
await page.route("**/*", (route) => {
  const url = new URL(route.request().url());
  if (
    url.origin !== "https://netdoctor.invalid" ||
    !["/", "/app.css", "/app.js", "/mark.svg"].includes(url.pathname)
  ) {
    outside.push(url.toString());
    return route.abort();
  }
  return route.fulfill({
    path: resolve(
      "dist/desktop",
      url.pathname === "/" ? "index.html" : url.pathname.slice(1),
    ),
  });
});
await page.exposeFunction("localRequest", async (input) => {
  const call = last.then(async () => {
    if (["state", "watch"].includes(input.op) && commands.includes("begin"))
      await firstMeasurement.promise;
    commands.push(input.op);
    app.stdin.write(JSON.stringify(input) + "\n");
    const line = await lines.next();
    if (line.done) throw Error("Процесс ядра завершился");
    const { error, value } = JSON.parse(line.value);
    if (error) throw Error(error);
    if (stressProfile && input.op === "company_profile" && value) {
      Object.assign(value.profile, {
        name: "Д".repeat(56),
        greeting: "Д".repeat(160),
        hours: "Д".repeat(80),
        support_url: "https://support.example.org/".padEnd(240, "a"),
      });
    }
    return value;
  });
  last = call.catch(() => undefined);
  return call;
});
await page.addInitScript(() => {
  window.polls = 0;
  window.__TAURI_INTERNALS__ = {
    invoke: (cmd, { input }) => {
      if (cmd !== "execute") throw Error("Неверная команда Tauri");
      if (["state", "watch"].includes(input.op)) ++window.polls;
      return window.localRequest(input);
    },
  };
});
const button = (name) => page.getByRole("button", { name, exact: true });
const heading = (name) =>
  page.getByRole("heading", { name, exact: true }).waitFor();
const click = async (name) => button(name).click();
try {
  await page.clock.install();
  await page.goto("https://netdoctor.invalid/");
  await heading("Проверка связи");
  if (process.env.ND_COMPANY_TEST) {
    await page.setViewportSize({ width: 1280, height: 1180 });
    await click("Подключить компанию");
    await heading("Подключение компании");
    const address = page.getByLabel("Сайт компании");
    await address.fill("http://support.example.org");
    await click("Проверить адрес");
    await page.getByText(/Введите адрес кабинета/).waitFor();
    await address.fill(process.env.ND_COMPANY_TEST);
    await click("Проверить адрес");
    await page.getByText("Северная связь", { exact: true }).waitFor();
    await page.getByText(/До 2 сут. после отправки/).waitFor();
    assert.ok(await button("Подключить компанию").last().isDisabled());
    await page.getByLabel(/Я сверил название/).check();
    await page.clock.fastForward(250);
    const helpButton = button("Контакты поддержки");
    const welcome = page.getByText("Здесь можно проверить подключение", {
      exact: true,
    });
    assert.equal(await helpButton.count(), 0);
    assert.equal(await welcome.count(), 0);
    assert.ok(!commands.includes("company_profile"));
    await screenshot("connection");
    await button("Подключить компанию").last().click();
    await heading("Проверка связи");
    await welcome.waitFor();
    await helpButton.click();
    await click("Проверить подключение компании");
    await heading("Подключено");
    await click("Перейти в локальный режим");
    await heading("Сохранённые компании");
    await screenshot("saved");
    assert.equal(await helpButton.count(), 0);
    assert.equal(await welcome.count(), 0);
    await click("Выбрать");
    await heading("Проверка связи");
    await button("Северная связь").waitFor();
    await page.setViewportSize({ width: 1190, height: 814 });
    await welcome.waitFor();
    await helpButton.focus();
    await page.keyboard.press("Enter");
    const help = page.getByRole("dialog", { name: "Служба поддержки" });
    await help
      .getByText("https://support.example.org/help", { exact: true })
      .waitFor();
    assert.ok(await help.getByText("По будням", { exact: true }).isVisible());
    assert.ok(
      await help.getByText("+7 (000) 000-00-00", { exact: true }).isVisible(),
    );
    const corner = await help
      .locator("canvas")
      .evaluate((el) =>
        Array.from(el.getContext("2d").getImageData(1, 1, 1, 1).data),
      );
    assert.deepEqual(corner, [25, 88, 187, 255]);
    assert.equal(await help.locator("a").count(), 0);
    await screenshot("connected-help");
    await page.setViewportSize({ width: 780, height: 600 });
    assert.ok(await help.evaluate((el) => el.scrollWidth === el.clientWidth));
    await page.keyboard.press("Escape");
    await help.waitFor({ state: "hidden" });
    assert.ok(await helpButton.evaluate((el) => el === document.activeElement));
    await screenshot("connected-small");
    await page.setViewportSize({ width: 1190, height: 814 });
    assert.equal(commands.filter((cmd) => cmd === "company_profile").length, 2);
    assert.equal(commands.includes("share"), false);
  }
  await screenshot(process.env.ND_COMPANY_TEST ? "connected" : "start");
  await click("Раньше");
  await click("Настроить наблюдение");
  assert.equal(await page.getByRole("switch").isChecked(), true);
  await page.getByRole("switch").uncheck();
  await page.getByText("Пример E8").click();
  await heading("Разбор эпизода");
  await page.getByText(/По кабелю связь стабильна/).waitFor();
  await page
    .getByText(/18 из 180/)
    .first()
    .waitFor();
  await page.getByText(/19 из 180/).waitFor();
  await page.getByText("Правила · rules.v5").waitFor();
  await page.getByText(/Совместные пропуски.*10%/).waitFor();
  const jump = button("К отметке 01:25");
  assert.equal(await jump.count(), 1);
  await jump.focus();
  await page.keyboard.press("Enter");
  const sample = page.getByRole("slider", { name: "Время попытки" });
  assert.equal(await sample.inputValue(), "85");
  assert.match(
    await sample.getAttribute("aria-valuetext"),
    /01:25.*Шлюз.*Нет ответа.*TCP.*Нет замера/,
  );
  assert.match(
    await page.locator(".readings").textContent(),
    /Узел A · Нет ответа/,
  );
  assert.match(await page.locator(".legend").textContent(), /Тайм-аут/);
  assert.match(
    await page.locator(".readings").textContent(),
    /Имя DNS · 20 мс/,
  );
  assert.equal(await page.locator(".timeline > svg > circle").count(), 1);
  const primary = page.getByText("Первичная оценка");
  await primary.focus();
  await page.keyboard.press("Enter");
  await page.getByText(/Сравните с кабелем/).waitFor();
  await page.keyboard.press("Enter");
  assert.doesNotMatch(await page.locator(".legend").textContent(), /TCP/);
  await page.getByRole("heading", { name: "Хронология" }).click();
  await screenshot("episode");
  await page.getByRole("combobox", { name: "Интервал" }).selectOption("1");
  assert.equal(await jump.count(), 0);
  assert.equal(await sample.inputValue(), "179");
  assert.equal(await page.locator(".timeline > svg > circle").count(), 4);
  assert.doesNotMatch(
    await page.locator(".readings").textContent(),
    /Нет ответа/,
  );
  await click("Открыть отчёт");
  await heading("Предпросмотр отчёта");
  await page.getByText("Посмотреть точный состав отчёта").click();
  assert.match(await page.locator("pre").innerText(), /diagnose.v1/);
  await page.reload();
  await page.getByRole("button", { name: /^История/ }).click();
  await page.getByText(/Пример E8 ·/).click();
  await heading("Разбор эпизода");
  await page.getByRole("button", { name: /^История/ }).click();
  await page.getByRole("button", { name: /Удалить сеанс/ }).click();
  await click("Удалить запись");
  await heading("Записей пока нет");
  await click("К проверке");
  await page.getByText("Разрешения и трафик").click();
  await page.getByLabel(/Проверять текущий шлюз/).uncheck();
  await click("Начать проверку");
  await heading("Проверяем связь");
  await page.getByText("TCP к узлу A").first().waitFor();
  await page.getByText("В этом интервале пока нет попыток").waitFor();
  assert.equal(await page.locator(".timeline > svg").count(), 0);
  firstMeasurement.resolve();
  await sample.waitFor();
  const plot = await page.locator(".timeline").evaluate((panel) => {
    const readings = Array.from(
      panel.querySelectorAll(".readings span"),
      (element) => element.textContent,
    );
    return {
      readings,
      markers: panel.querySelectorAll(":scope > svg > circle").length,
      ticks: Array.from(
        panel.querySelectorAll(":scope > svg text"),
        (element) => element.textContent,
      ),
    };
  });
  assert.equal(plot.readings.length, 5);
  assert.equal(plot.readings[0], "Шлюз · Нет разрешения");
  assert.equal(
    plot.markers,
    plot.readings.filter((text) => /\d+ мс$/.test(text)).length,
  );
  assert.ok(plot.ticks.length >= 5);
  assert.equal(new Set(plot.ticks).size, plot.ticks.length);
  assert.match(
    await page.locator(".intro").textContent(),
    /Стенд на этом устройстве/,
  );
  assert.doesNotMatch(
    await page.locator(".intro").textContent(),
    /интернет пока не подтверждён/,
  );
  await screenshot("live");
  const polls = await page.evaluate(() => {
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: true,
    });
    document.dispatchEvent(new Event("visibilitychange"));
    return window.polls;
  });
  await page.clock.fastForward(3000);
  assert.equal(await page.evaluate(() => window.polls), polls);
  const resumed = await page.evaluate(() => {
    delete document.hidden;
    document.dispatchEvent(new Event("visibilitychange"));
    return window.polls;
  });
  assert.equal(resumed, polls + 1);
  await last;
  assert.ok(commands.includes("watch"));
  await button("Сейчас зависло").focus();
  await page.keyboard.press("Enter");
  await page.getByText(/Отметка сохранена/).waitFor();
  await page.getByRole("button", { name: /^К отметке / }).click();
  await click("К текущему замеру");
  assert.equal(await button("К текущему замеру").count(), 0);
  await click("Пауза");
  await heading("Пауза");
  assert.ok(await button("Сейчас зависло").isDisabled());
  await click("Продолжить");
  await heading("Проверяем связь");
  await click("Повтор без кабеля");
  await click("Завершить");
  await heading("Разбор эпизода");
  await page
    .getByText(/Нет разрешения/)
    .first()
    .waitFor();
  await click("Открыть отчёт");
  await page
    .getByText("Связь с интернетом в этом сеансе не проверялась.")
    .waitFor();
  const code = page.getByLabel("Код из обращения");
  await code.waitFor();
  const allow = page.getByLabel(/Передать эту сводку/);
  const study = page.getByLabel(/Разрешить использовать сводку/);
  assert.equal(await allow.isChecked(), false);
  assert.equal(await study.isChecked(), false);
  assert.ok(await button("Передать отчёт").isDisabled());
  assert.equal(commands.includes("share"), false);
  if (process.env.ND_COMPANY_TEST) {
    await page.getByText(/Срок кода — до 120 сек./).waitFor();
    await page.getByText(/по коду обращения на срок до 2 сут./).waitFor();
  }
  await screenshot(process.env.ND_COMPANY_TEST ? "preview-company" : "preview");
  if (process.env.ND_TEST_LINK) {
    await code.fill(process.env.ND_TEST_LINK);
    assert.ok(await button("Передать отчёт").isDisabled());
    await allow.check();
    await click("Передать отчёт");
    await page.getByText(/Отчёт передан/).waitFor();
    assert.equal(commands.filter((x) => x === "share").length, 1);
    await click("Приватность");
    await click("Отозвать доступ");
    await page.getByText(/допуск к обучению отозваны/).waitFor();
    await click("Удалить копию с сервера");
    await click("Подтвердить удаление");
    await page.getByText(/нет доступной копии/).waitFor();
    await click("Проверка");
  } else {
    await click("Новая проверка");
  }
  for (const [width, height] of [
    [780, 610],
    [1440, 900],
  ]) {
    await page.setViewportSize({ width, height });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await screenshot("screen-" + width);
  }
  if (process.env.ND_COMPANY_TEST) {
    assert.equal(commands.filter((cmd) => cmd === "company_profile").length, 3);
    stressProfile = true;
    await page.setViewportSize({ width: 780, height: 600 });
    await page.reload();
    await page.getByText("Д".repeat(160), { exact: true }).waitFor();
    await click("Контакты поддержки");
    const help = page.getByRole("dialog", { name: "Служба поддержки" });
    await help.getByText("Д".repeat(80), { exact: true }).waitFor();
    assert.ok(
      await help.evaluate(
        (el) =>
          el.clientWidth === el.scrollWidth && el.offsetHeight <= innerHeight,
      ),
    );
    assert.ok(
      await page.evaluate(
        () =>
          document.querySelector("main").scrollWidth <=
          document.querySelector("main").clientWidth,
      ),
    );
    await click("Закрыть контакты");
    assert.equal(commands.filter((cmd) => cmd === "company_profile").length, 4);
  }
  assert.equal(commands.includes("share"), Boolean(process.env.ND_TEST_LINK));
  assert.deepEqual(outside, []);
  assert.deepEqual(errors, []);
  console.log(
    "Desktop E2E OK",
    commands.length,
    "commands, 0 web requests outside app",
  );
} finally {
  firstMeasurement.resolve();
  await browser.close();
  await last;
  app.stdin.end();
  const [code] = await finished;
  await rm(database, { recursive: true, force: true });
  assert.equal(code, 0);
}
