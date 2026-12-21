import { test, expect, type Page } from "@playwright/test";
import { tracker } from "./promises.fixture";

const open = async (page: Page, list: number, body: object | null) => {
  await page.route(`**/api/promises/${list}`, (route) =>
    body ? route.fulfill({ json: body }) : route.fulfill({ status: 404, json: { detail: "none" } }),
  );
  await page.goto(`/?list=${list}`);
};

test("votes for and against a paired bill stand side by side with its source", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await open(page, 3, tracker);
  const item = page.locator("details").filter({ hasText: "Pertvarkysime antrąją" });
  await expect(item.locator(".status")).toContainText("Projektai: 2 · balsavimai: 3");
  await item.locator("summary").click();
  const [checked, found] = [item.locator("section").nth(0), item.locator("section").nth(1)];
  await expect(checked).toContainText("Ryšys patikrintas 2026-12-19");
  await expect(checked).toContainText("32 straipsnio");
  await expect(checked.locator(".counts span")).toHaveText(["0už", "49prieš", "1susilaikė", "4nebalsavo"]);
  await expect(checked.locator(".counts")).toHaveAttribute("href", /basis=nomination/);
  await expect(checked.locator(".subject")).toHaveAttribute("href", "?v=-56334");
  await expect(checked.getByRole("link", { name: /Projektas XVP-374/ })).toHaveAttribute("href", /e-seimas/);
  await checked.getByRole("button", { name: /pataisų ir procedūros · 1/ }).click();
  await expect(checked.locator(".counts")).toHaveCount(2);

  await expect(found).toContainText("Rado paieška, žmogus netikrino");
  await expect(found).toContainText("balsas už tokį siūlymą nėra balsas už projektą");
  await expect(found.locator(".counts span")).toHaveText(["30už formuluotę A", "2už formuluotę B", "0susilaikė", "22nebalsavo"]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);

  await expect(page.locator(".promises")).not.toContainText(/ištesėt|sulaužyt|neįvykdyt/);
});

test("a passage without bills says the search can miss things", async ({ page }) => {
  await open(page, 3, tracker);
  const item = page.locator("details").nth(1);
  await expect(item.locator(".status")).toContainText("Projektų nerasta");
  await item.locator("summary").click();
  await expect(item).toContainText("paieška gali praleisti");
  await expect(item).toContainText("2026-09-10");
  await page.getByRole("button", { name: "English" }).click();
  await expect(item).toContainText("That does not mean nothing was done");
});

test("pairs that are not loaded are not reported as none found", async ({ page }) => {
  await open(page, 3, null);
  await expect(page.getByRole("alert")).toContainText("Tai nereiškia, kad jų nėra");
  await expect(page.locator("main details").first().locator(".status")).toContainText("Projektai neįkelti");
  await expect(page.getByText("Projektų nerasta")).toHaveCount(0);
});

test("a list without MPs shows only the chamber's result", async ({ page }) => {
  await open(page, 3, { ...tracker, nominees: 0 });
  const item = page.locator("details").filter({ hasText: "Pertvarkysime antrąją" });
  await item.locator("summary").click();
  await expect(item.locator("section").first()).toContainText("Šio sąrašo iškeltų Seimo narių nėra");
  await expect(item.locator("section").first()).toContainText("Visas Seimas: už 92");
  await expect(item.locator(".counts")).toHaveCount(0);
});
