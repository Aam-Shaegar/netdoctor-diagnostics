import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { design } from "./studio.mjs";

export async function publish({
  browser,
  page,
  click,
  seen,
  view,
  btn,
  input,
  capture,
}) {
  await design(browser, async (template) => {
    const choose = (value) =>
      input("setup_file").setInputFiles({
        name: "company.json",
        mimeType: "application/json",
        buffer: Buffer.from(JSON.stringify(value)),
      });
    const download = async () => {
      const file = page.waitForEvent("download");
      await click("Скачать текущий шаблон");
      const data = await file;
      assert.equal(data.suggestedFilename(), "netdoctor-setup.json");
      return JSON.parse(await readFile(await data.path(), "utf8"));
    };
    const published = () =>
      page.evaluate(async () => {
        const response = await fetch("/install/company.json", {
          cache: "no-store",
        });
        if (!response.ok) throw Error();
        const { profile, report_days, grant_seconds } = await response.json();
        return { profile, report_days, grant_seconds };
      });
    const writes = [];
    const record = (r) => {
      if (r.url().includes("/api/v1/company/template") && r.method() !== "GET")
        writes.push(r.method());
    };
    page.on("request", record);
    await click("Настроить из файла");
    await seen("Настройка из файла");
    const source = page.waitForEvent("download");
    await page
      .getByRole("link", { name: "Скачать автономный конструктор" })
      .click();
    const local = await source;
    assert.equal(local.suggestedFilename(), "NetDoctor.html");
    assert.ok(
      (await readFile(await local.path())).equals(
        await readFile("dist/studio/NetDoctor.html"),
      ),
    );
    const previous = await download();
    const publicPrevious = await published();
    assert.deepEqual(Object.keys(previous).sort(), [
      "format",
      "profile",
      "terms",
      "unit",
    ]);
    assert.equal(previous.terms.report_days, 10);
    assert.deepEqual(previous.profile, publicPrevious.profile);
    await choose({ ...template, installation: "unexpected" });
    await page.getByText(/Выберите шаблон NetDoctor/).waitFor();
    assert.deepEqual(writes, []);
    await choose({ ...template, unit: { code: "NDT", digits: 2 } });
    await page.getByText(/Единицы расчёта не совпадают/).waitFor();
    assert.equal(await btn("Применить шаблон").count(), 0);
    const apply = async () => {
      await click("Применить шаблон");
      await seen("Шаблон применён. Профиль и условия сохранены.");
      await seen("Проверка запуска");
    };
    await choose(template);
    await input("confirm_shorter").waitFor();
    assert.equal(await page.locator(".setup-diff tbody tr").count(), 15);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.mouse.move(0, 0);
    await page.waitForFunction(() => document.getAnimations().length === 0);
    await capture("setup");
    await view(366, 795);
    await page.locator(".setup-diff").scrollIntoViewIfNeeded();
    await capture("setup-phone");
    await input("confirm_org").fill("north");
    assert.ok(await btn("Применить шаблон").isDisabled());
    await input("confirm_shorter").check();
    await input("confirm_org").fill("south");
    assert.ok(await btn("Применить шаблон").isDisabled());
    assert.deepEqual(await published(), publicPrevious);
    await input("confirm_org").fill("north");
    await apply();
    await view(1376, 900);
    assert.deepEqual(await published(), {
      profile: template.profile,
      report_days: template.terms.report_days,
      grant_seconds: template.terms.grant_seconds,
    });
    await click("Профиль");
    await page.locator('[name="hours"]:visible').waitFor();
    assert.equal(await input("hours").inputValue(), template.profile.hours);
    await click("Запуск");
    await click("Настроить из файла");
    assert.deepEqual(await download(), template);
    await choose(template);
    await seen("Настройки уже совпадают с шаблоном.");
    assert.equal(await btn("Применить шаблон").count(), 0);
    await choose(previous);
    await input("confirm_org").fill("north");
    assert.equal(await input("confirm_shorter").count(), 0);
    await apply();
    assert.deepEqual(await published(), publicPrevious);
    page.off("request", record);
    assert.deepEqual(writes, ["POST", "POST", "PUT", "POST", "POST", "PUT"]);
    console.log(
      "Профиль и тарифы · предварительная проверка, две блокировки, публикация и восстановление",
    );
  });
}
