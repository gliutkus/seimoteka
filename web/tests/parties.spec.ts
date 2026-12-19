import { test, expect } from "@playwright/test";
import { tracker } from "./promises.fixture";

test.beforeEach(({ page }) => page.route("**/api/promises/*", (route) => route.fulfill({ json: tracker })));

test("party directory to programme, related bill and vote", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/");
  await page.getByRole("link", { name: "Partijos", exact: true }).click();
  await expect(page.locator(".directory a")).toHaveCount(9);
  await expect(page.locator(".directory")).not.toContainText("Laisvės partija");
  await expect(page.locator(".directory")).toContainText("Laisvė ir teisingumas");
  await page.getByRole("searchbox").fill("socialdemokratu");
  await page.locator(".directory a").click();
  await page.getByRole("combobox").selectOption("Pensijos");
  const item = page.locator("details").filter({ hasText: "Pertvarkysime antrąją" });
  await item.locator("summary").click();
  await expect(item.locator("section").first()).toContainText("32 straipsnio");
  await expect(item.locator('a[href*="vrk-2024.pdf"]')).toHaveAttribute("href", /page=10/);
  await expect(item.locator("section .subject").first()).toHaveAttribute("href", "?v=-56334");
  await expect(item.locator("section .counts").first()).toHaveAttribute("href", /basis=nomination/);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.getByRole("button", { name: "Balsavimai", exact: true }).click();
  await page.getByRole("combobox").selectOption("split");
  await expect(page.locator(".tally").first()).toBeVisible();
  await page.getByRole("button", { name: "Narių veikla" }).click();
  await expect(page.locator(".mp-row").first()).toHaveAttribute("href", /mp=/);
});

test("programme remains available when the list has no recorded MPs", async ({ page }) => {
  await page.goto("/?list=4");
  await expect(page.getByText(/priskirtų Seimo narių balsų nerasta/)).toBeVisible();
  await expect(page.locator("details").first()).toBeVisible();
  await page.getByRole("button", { name: "English" }).click();
  await expect(page.getByRole("button", { name: "Promise tracker" })).toBeVisible();
});

test("the election archive retains programmes outside the parliamentary directory", async ({ page }) => {
  await page.goto("/?list=");
  await page.getByRole("link", { name: /programų archyvas/ }).click();
  await expect(page.locator(".directory a")).toHaveCount(15);
  await page.getByRole("link", { name: "Laisvės partija", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Laisvės partija" })).toBeVisible();
  await page.locator(".back").click();
  await expect(page.locator(".directory a")).toHaveCount(15);
  await page.getByRole("link", { name: /Tik Seime/ }).click();
  await expect(page.locator(".directory a")).toHaveCount(9);
});
