import { expect, test } from "@playwright/test";

test("Vilnius morning, calendar navigation, dated records and chat", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-09-21T22:30:00Z"));
  await page.setViewportSize({ width: 375, height: 812 });
  await page.route("**/brief/index.json", (route) =>
    route.fulfill({ json: { "2026-09-21": [1, 0], "2026-09-22": [0, 1] } }),
  );
  await page.route("**/brief/2026-09.json", (route) =>
    route.fulfill({
      json: {
        "2026-09-21": { votes: [{ time: "11:00", title: "Įstatymo pakeitimas", id: -42, result: "pritarta" }] },
        "2026-09-22": { agenda: [{ time: "12:00", title: "Planuojamas svarstymas", url: "https://www.lrs.lt/" }] },
      },
    }),
  );
  await page.goto("/");
  await expect(page.getByRole("link", { name: /Įstatymo pakeitimas/ })).toHaveAttribute("href", "?v=-42");
  await expect(page.getByRole("link", { name: /Planuojamas svarstymas/ })).toHaveAttribute(
    "href",
    "https://www.lrs.lt/",
  );
  await expect(page.getByRole("button", { name: /2026-09-22/ })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "2026-09-20" }).click();
  await expect(page.getByText("Šios dienos darbotvarkės neturime.")).toBeVisible();
  await page.getByRole("button", { name: "Kitas mėnuo" }).click();
  await expect(page.getByRole("button", { name: "2026-10-01" })).toBeVisible();
  await page.getByRole("button", { name: "Šiandien" }).click();
  await expect(page.getByRole("heading", { name: "Ryto apžvalga" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.getByRole("button", { name: "Užduoti savo klausimą" }).click();
  await expect(page.getByRole("textbox")).toBeFocused();
});

test("brief outage leaves chat and the dated feature available", async ({ page }) => {
  await page.route("**/brief/index.json", (route) => route.fulfill({ status: 503 }));
  await page.goto("/");
  await expect(page.locator(".morning [role=status]")).toBeVisible();
  await expect(page.locator(".lead a")).toHaveAttribute("href", "?v=-61279");
  await expect(page.getByRole("textbox")).toBeEditable();
});

test("dedicated chat keeps the draft and supports Back and reload", async ({ page }) => {
  await page.goto("/");
  const input = page.getByRole("textbox");
  await input.fill("Kaip balsavo Seimas?");
  await page.getByRole("button", { name: "Užduoti savo klausimą" }).click();
  await expect(page).toHaveURL(/\?chat=1$/);
  await expect(page.locator(".daily-grid, .morning")).toHaveCount(0);
  await expect(input).toHaveValue("Kaip balsavo Seimas?");
  await expect(input).toBeFocused();
  await page.goBack();
  await expect(page.locator(".home footer")).toBeVisible();
  await page.goForward();
  await page.reload();
  await expect(page.locator(".chat-shell")).toBeVisible();
  await expect(input).toBeFocused();
});
