import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";

export async function checkClock(browser, path) {
  const page = await browser.newPage();
  const base = Date.UTC(2026, 3, 12, 12, 25);
  const at = (delta) => page.clock.setFixedTime(base + delta);
  const copy = page.locator('[data-field="otp"]');
  const ready = () =>
    page.waitForFunction(
      () => document.getElementById("otp").value.length === 6,
    );
  page.setDefaultTimeout(4000);
  try {
    await at(24000);
    await page.goto(pathToFileURL(path).href);
    await ready();
    assert.ok(await copy.isEnabled());
    await at(26000);
    await page.waitForFunction(() =>
      document.getElementById("remaining").textContent.includes("4 с"),
    );
    assert.ok(
      await copy.isDisabled(),
      "Нельзя копировать почти просроченный код",
    );
    assert.ok(!(await page.locator("#otp").inputValue()));
    await page.locator('[data-role="engineer"]').click();
    assert.ok(await copy.isDisabled());
    await at(30000);
    await ready();
    assert.ok(await copy.isEnabled());
    assert.equal(await page.locator("#otp").getAttribute("type"), "password");
    await at(61500);
    await page.evaluate(() =>
      document.dispatchEvent(new Event("visibilitychange")),
    );
    await ready();
    assert.ok(await copy.isEnabled());
    assert.equal(await page.locator("#login").inputValue(), "engineer");
  } finally {
    await page.close();
  }
}
