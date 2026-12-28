import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { chromium } from "playwright-core";

const [file, temporary] = process.argv.slice(2);
const url = pathToFileURL(file).href;
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({
  locale: "ru-RU",
  acceptDownloads: true,
});
context.setDefaultTimeout(7500);
const faults = [];
context.on("request", (r) => {
  if (!/^(file|blob|data):/.test(r.url()))
    faults.push(new URL(r.url()).protocol);
});
context.on("page", (tab) => {
  tab.on("pageerror", (error) => faults.push(error.message.slice(0, 120)));
  tab.on("console", (event) => {
    if (event.type() === "error") faults.push(event.text().slice(0, 160));
  });
});
const page = await context.newPage();
const btn = (name) => page.getByRole("button", { name, exact: true });
const field = page.getByRole("searchbox");
async function size(width, tab = page) {
  await tab.setViewportSize({ width, height: 940 });
  await tab.evaluate(() => document.fonts.ready);
  assert.ok(
    await tab.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    "Ширина " + width,
  );
}
async function shot(name, tab = page) {
  if (process.env.ND_CAPTURES)
    await tab.screenshot({
      path: join(process.env.ND_CAPTURES, "manual-" + name + ".png"),
    });
}
async function open(key) {
  await page.goto(url + "#" + key);
  await page.waitForFunction(
    (value) => document.querySelector("main h1")?.textContent === value,
    library.pages.find((p) => p.id === key).title,
  );
}
async function pdf(tab) {
  const doc = await tab.pdf({ preferCSSPageSize: true, printBackground: true });
  assert.equal(
    (doc.toString("latin1").match(/\/Type\s*\/Page\b/g) ?? []).length,
    1,
    "Памятка должна уместиться на A4",
  );
}
async function upload(item) {
  await page.locator("input[type=file]").setInputFiles({
    name: "setup.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(item)),
  });
}
async function save(id) {
  const download = page.waitForEvent("download");
  await btn("Сохранить памятку").click();
  const saved = await download;
  assert.equal(saved.suggestedFilename(), "NetDoctor-Help.html");
  const output = join(temporary, id + ".html");
  await saved.saveAs(output);
  const text = readFileSync(output, "utf8");
  assert.ok(
    !/<script|<iframe|<form|<input|<a\s|onerror=|setup\.v1|line_minor|monthly_cap|736290127|984512763|NDT|operations-|github\.com/i.test(
      text,
    ),
  );
  assert.ok(
    text.includes("script-src 'none'") && text.includes("default-src 'none'"),
  );
  const second = await context.newPage();
  await second.goto(pathToFileURL(output).href);
  await second.locator(".sheet").waitFor();
  await pdf(second);
  for (const width of [1344, 760, 390, 320]) await size(width, second);
  return second;
}
let library;
const offer = {
  format: "setup.v1",
  unit: { code: "NDT", digits: 2 },
  profile: {
    format: "profile.v1",
    name: "Северная связь",
    initials: "СС",
    palette: "blue",
    greeting: "Сравните соединение рядом с роутером и по кабелю.",
    hours: "Каждый день с 8 до 20",
    support_url: "https://help.example.org/call",
    phone: "+7 (000) 000-00-00",
    logo: null,
  },
  terms: {
    grant_seconds: 180,
    report_days: 7,
    monthly_cap: 18731,
    line_minor: 736290127,
    setup_minor: 984512763,
    minute_minor: 190,
    visit_minor: 1932,
  },
};
try {
  await context.setOffline(true);
  await page.addInitScript(() =>
    Object.defineProperty(navigator, "clipboard", {
      value: {
        writeText: async (text) => {
          window.stored = text;
        },
      },
    }),
  );
  await page.goto(url);
  await page.locator(".banner").waitFor();
  library = await page
    .locator("#pages")
    .evaluate((e) => JSON.parse(e.textContent));
  assert.ok(library.pages.length >= 46);
  assert.equal(
    new Set(library.pages.map((p) => p.id)).size,
    library.pages.length,
  );
  for (const width of [1440, 1120, 920, 768, 390, 320]) {
    await size(width);
    if (width === 1440 || width === 390) await shot("home-" + width);
  }
  await btn("Открыть разделы").click();
  await page.locator("dialog[open]").waitFor();
  await page.keyboard.press("Escape");
  await page.locator("dialog").waitFor({ state: "hidden" });
  await size(1366);
  for (const choice of await page.locator(".roles button").all()) {
    await choice.click();
    assert.equal(await choice.getAttribute("aria-pressed"), "true");
    for (const anchor of await page.locator(".steps > a").all()) {
      const slug = (await anchor.getAttribute("href")).slice(1);
      assert.ok(library.pages.some((p) => p.id === slug));
    }
  }
  await page.keyboard.press("/");
  assert.ok(await field.evaluate((e) => document.activeElement === e));
  await field.fill("нетсовпаденийабв");
  await page.getByText("Совпадений нет.", { exact: false }).waitFor();
  await field.fill("сверка прав");
  await page.locator(".matches a").first().click();
  await page.locator(".chapter").waitFor();
  assert.equal(await field.inputValue(), "");
  await open("operations-permissions");
  await page.locator("button.copy").first().click();
  assert.ok(
    await page.evaluate(() => window.stored.includes("export-privacy")),
  );
  await page.locator(".toc a").last().click();
  await page.waitForFunction(() => document.activeElement?.tagName === "H2");
  await shot("section");
  await page.keyboard.press("Control+k");
  await field.fill("пилот");
  await page.keyboard.press("Escape");
  assert.equal(await field.inputValue(), "");
  let links = 0;
  const known = new Set(library.pages.map((p) => p.id));
  const anchors = new Set();
  const destinations = new Set();
  for (const entry of library.pages) {
    await open(entry.id);
    const audit = await page.locator(".chapter").evaluate((el) => ({
      ids: [...el.querySelectorAll("[id]")].map((e) => e.id),
      links: [...el.querySelectorAll("a[href]")].map((a) => [
        a.getAttribute("href"),
        a.target,
        a.rel,
      ]),
      forbidden: el.querySelectorAll("script,iframe,img,style,form,object")
        .length,
      raw: el.innerText.includes("sequenceDiagram"),
    }));
    assert.equal(audit.forbidden, 0);
    assert.ok(!audit.raw);
    for (const id of audit.ids) {
      assert.ok(!anchors.has(id), id);
      anchors.add(id);
    }
    for (const [ref, target, rel] of audit.links) {
      if (ref.startsWith("#"))
        destinations.add(decodeURIComponent(ref.slice(1)));
      else {
        assert.ok(
          ref.startsWith("https:") || ref.startsWith("http://127.0.0.1:8710/"),
        );
        assert.equal(target, "_blank");
        assert.ok(rel.includes("noopener") && rel.includes("noreferrer"));
      }
      links++;
    }
    await size(375);
  }
  for (const ref of destinations)
    assert.ok(known.has(ref) || anchors.has(ref), ref);
  console.log(
    "Проверено глав",
    library.pages.length,
    "ссылок",
    links,
    "заголовков",
    anchors.size,
  );
  await page.goto(url + "#memo");
  await page.locator(".sheet").waitFor();
  const neutral = await save("plain");
  assert.equal(await neutral.locator(".contact").count(), 0);
  await neutral.close();
  await upload({ ...offer, extra: "unexpected" });
  await page.getByRole("alert").waitFor();
  assert.ok(await btn("Сохранить памятку").isDisabled());
  await upload({
    ...offer,
    profile: { ...offer.profile, name: "<em>Нет</em>" },
  });
  await page.getByText("Введите название", { exact: false }).waitFor();
  await upload(offer);
  await page.getByText("Шаблон проверен").waitFor();
  const host = page.locator("#company-host");
  await host.fill("http://care.example.org/private");
  assert.ok(await btn("Сохранить памятку").isDisabled());
  await host.fill("https://care.example.org/");
  for (const width of [320, 390, 830, 1040, 1376]) await size(width);
  await shot("maker");
  let client = await save("personal");
  const visible = await client.locator(".sheet").innerText();
  for (const field of [
    "Северная связь",
    "180 с",
    "7 дн.",
    "https://care.example.org",
    "https://help.example.org/call",
  ])
    assert.ok(visible.includes(field));
  await size(950, client);
  await shot("personal", client);
  await client.close();
  const extreme = {
    ...offer,
    profile: {
      ...offer.profile,
      logo: Buffer.alloc(96 * 96 * 4, 220).toString("base64"),
      name: "Я".repeat(56),
      hours: "Ч".repeat(80),
      greeting: "Ш".repeat(160),
      support_url: "https://help.example.org/" + "Z".repeat(210),
    },
  };
  await upload(extreme);
  await page.locator("canvas").waitFor();
  await host.fill("abcd.".repeat(47) + "org");
  await pdf(page);
  const logo = await save("longest");
  assert.ok(
    await logo.locator(".wordmark img").evaluate((e) => e.naturalWidth === 96),
  );
  await logo.close();
  await btn("Сбросить").click();
  assert.equal(await host.inputValue(), "");
  assert.equal(await page.locator(".contact").count(), 0);
  assert.deepEqual(faults, []);
  console.log(
    "6 ширин, клавиатура, поиск, копирование и 3 памятки. Печать A4, коммерческих полей и сетевых запросов нет",
  );
} finally {
  if (faults.length) console.log(faults.slice(0, 3));
  await browser.close();
}
