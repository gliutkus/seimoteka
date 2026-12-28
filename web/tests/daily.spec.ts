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

const lead = {
  id: -61279, day: "2026-12-17", title: "Tikslinių kompensacijų įstatymo pakeitimo įstatymo projektas (Nr. XVP-1640(2))",
  result: "pritarta", for: 103, against: 4, abstain: 3, lt: "Seimas sprendė dėl kompensacijų.", en: null,
};

test("brief outage leaves chat and the latest vote available", async ({ page }) => {
  await page.route("**/brief/index.json", (route) => route.fulfill({ status: 503 }));
  await page.route("**/brief/now.json", (r) => r.fulfill({ json: { lead, sittings: [], checked: null } }));
  await page.goto("/");
  await expect(page.locator(".morning [role=status]")).toBeVisible();
  await expect(page.locator(".lead a")).toHaveAttribute("href", "?v=-61279");
  await expect(page.locator(".lead h2")).toHaveText("Tikslinių kompensacijų įstatymo pakeitimo įstatymo projektas");
  await expect(page.locator(".lead")).toContainText("Už – 103, prieš – 4, susilaikė – 3. Rezultatas: pritarta.");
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

test("latest votes have a finite range and direct navigation to the last page", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-12-19T10:00:00Z"));
  await page.setViewportSize({ width: 375, height: 812 });
  const votes = Array.from({ length: 86 }, (_, i) => ({ id: i + 1, title: `Balsavimas ${i + 1}`, time: "12:00" }));
  await page.route("**/brief/index.json", (r) => r.fulfill({ json: { "2026-12-17": [86, 0] } }));
  await page.route("**/brief/2026-12.json", (r) => r.fulfill({ json: { "2026-12-17": { votes } } }));
  await page.goto("/");
  const rows = page.locator(".morning .brief-row");
  const nav = page.locator(".brief-pages");
  await expect(rows).toHaveCount(10);
  await expect(nav.first()).toContainText("1–10 iš 86");
  await nav.first().getByLabel("Puslapis 9").click();
  await expect(rows).toHaveCount(6);
  await expect(rows.last()).toHaveAttribute("href", "?v=86");
  await expect(nav.last().getByLabel("Kitas puslapis")).toBeDisabled();
  await nav.last().getByLabel("Ankstesnis puslapis").click();
  await expect(nav.first()).toContainText("71–80 iš 86");
  await expect(rows).toHaveCount(10);
  await nav.first().getByLabel("Puslapis 1", { exact: true }).click();
  await expect(rows.first()).toHaveAttribute("href", "?v=1");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
});

test("a day without a sitting names the next one, only from a fresh check", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-12-21T08:00:00Z"));
  await page.route("**/brief/index.json", (r) => r.fulfill({ json: { "2026-12-17": [1, 1] } }));
  let checked = "2026-12-21";
  const sittings = [{ day: "2026-12-22", time: "10:00" }, { day: "2026-12-22", time: "14:00" }];
  await page.route("**/brief/now.json", (r) => r.fulfill({ json: { lead, sittings, checked } }));
  await page.goto("/");
  await expect(page.getByText("Šiandien posėdžio nėra. Kitas numatytas gruodžio 22 d., 10:00.")).toBeVisible();
  await page.getByRole("button", { name: "2026-12-22" }).click();
  await expect(page.getByText("Posėdis numatytas 10:00 ir 14:00. Darbotvarkė dar nepaskelbta.")).toBeVisible();
  checked = "2026-12-18";
  await page.reload();
  await expect(page.getByText("Seimo darbotvarkių šiuo metu nepavyksta patikrinti. Paskutinį kartą tikrinta gruodžio 18 d.")).toBeVisible();
});
