import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.route("**/api/votes/42", (route) =>
    route.fulfill({
      json: {
        id: 42,
        subject: "Projektas",
        voted_at: "2026-10-10",
        total_for: 1,
        total_against: 0,
        total_abstain: 0,
        fractions: [{ fraction: "F", listed: 2, choices: { uz: 1, nebalsavo: 1 } }],
        members: [
          { mp_id: 11, name: "Ona Testė", fraction: "F", choice: "uz", nominated_by: "Sąrašas" },
          {
            mp_id: 22,
            name: "Jonas Testas",
            fraction: "F",
            choice: "nebalsavo",
            party_at_vote: "Partija B",
            portrait_url: "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12'/%3E",
          },
        ],
      },
    }),
  );
  await page.goto("/?v=42");
});

test("hover to profile, without confusing nomination with membership", async ({ page }) => {
  const panel = page.getByRole("dialog");
  await expect(page.locator("[data-mp]")).toHaveCount(2);
  await page.locator('[data-mp="11"]').hover();
  await expect(panel).toContainText("OT");
  await expect(panel).toHaveCSS("animation-name", "mp-vote-enter");
  await expect(panel.locator(".mp-vote-surface")).toHaveCSS("animation-name", "mp-vote-rise");
  await expect(panel.locator(".mp-vote-details > div").first()).toHaveCSS("animation-name", "mp-vote-reveal");
  await expect(panel).toContainText("Frakcija balsavimo metu");
  await expect(panel).not.toContainText("Partija · Nežinoma");
  await expect(panel).toContainText("Iškėlė · Sąrašas");
  await expect(panel).toContainText("už");
  const link = panel.getByRole("link", { name: /Visas profilis/ });
  await link.hover();
  await expect(link).toBeVisible();
  await link.click();
  await expect(page).toHaveURL(/\?mp=11$/);
});

test("switch MP and navigate by keyboard", async ({ page }) => {
  await page.locator('[data-mp="11"]').focus();
  await page.keyboard.press("ArrowRight");
  const panel = page.getByRole("dialog");
  await expect(panel).toContainText("Jonas Testas");
  await expect(panel).not.toContainText("Ona");
  await expect(panel).toContainText("nebalsavo");
  await expect(panel).toContainText("Partija B");
  await expect(panel.locator("img")).toHaveJSProperty("naturalWidth", 12);
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await expect(panel.getByRole("link", { name: /Visas profilis/ })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(panel).toHaveCount(0);
});

test.describe("phone", () => {
  test.use({ hasTouch: true, viewport: { width: 360, height: 640 } });
  test("tap pins and outside tap closes", async ({ page }) => {
    await page.locator('[data-mp="22"]').tap();
    const panel = page.getByRole("dialog");
    await expect(panel).toBeVisible();
    const box = (await panel.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(360);
    expect(box.y + box.height).toBeLessThanOrEqual(640);
    await page.locator("h1").tap();
    await expect(panel).toHaveCount(0);
  });
});

test("reduced motion skips the preview entrance", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.locator('[data-mp="11"]').hover();
  await expect(page.getByRole("dialog")).toHaveCSS("animation-name", "none");
  await expect(page.locator(".mp-vote-surface")).toHaveCSS("animation-name", "none");
  await expect(page.locator(".mp-vote-details > div").first()).toHaveCSS("animation-name", "none");
});

test("local VRK portrait and dated declaration", async ({ page }) => {
  await page.route("**/api/votes/43", (route) =>
    route.fulfill({
      json: {
        id: 43,
        total_for: 1,
        total_against: 0,
        total_abstain: 0,
        fractions: [{ fraction: "F", listed: 1, choices: { uz: 1 } }],
        members: [{ mp_id: 90939, name: "Vaida Aleknavičienė", fraction: "F", choice: "uz" }],
      },
    }),
  );
  await page.goto("/?v=43");
  await page.locator("[data-mp]").hover();
  const panel = page.getByRole("dialog");
  await expect(panel.locator("img")).toHaveJSProperty("naturalWidth", 192);
  await expect(panel).toContainText("Lietuvos socialdemokratų partija");
  await expect(panel.getByRole("link", { name: /2024/ })).toHaveAttribute("href", /2437141.html$/);
});

test("scroll dismisses a pinned preview and the next MP is immediately reachable", async ({ page }) => {
  const panel = page.getByRole("dialog");
  await page.locator('[data-mp="11"]').click();
  await panel.hover();
  await page.mouse.wheel(0, -180);
  await expect(panel).toHaveCount(0);
  await page.locator('[data-mp="22"]').hover();
  await expect(panel).toContainText("Jonas Testas");
});

test("scrolling a dot under the pointer does not open a preview", async ({ page }) => {
  const dot = page.locator('[data-mp="11"]');
  await expect(dot).toBeVisible();
  await page.evaluate(() => {
    document.body.style.paddingBottom = "800px";
    window.scrollTo(0, 100);
  });
  const box = (await dot.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2 + 100);
  await page.evaluate(() => window.scrollTo(0, 0));
  await expect(dot).toHaveJSProperty("tagName", "circle");
  await expect.poll(() => dot.evaluate((el) => el.matches(":hover"))).toBe(true);
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("party link preserves vote and nomination basis on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 720 });
  await page.locator('[data-mp="11"]').click();
  await page.getByRole("link", { name: /Sąrašas/ }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Sąrašas");
  await expect(page.getByText("1 / 1")).toBeVisible();
  await expect(page.getByText(/Tai nepatvirtina narystės/)).toBeVisible();
  await expect(page.getByText("Jonas Testas")).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.getByRole("link", { name: /Grįžti/ }).click();
  await expect(page).toHaveURL(/\?v=42$/);
});

test("split excludes non-voters and filters members independently of totals", async ({ page }) => {
  await page.route("**/api/votes/44", (route) =>
    route.fulfill({
      json: {
        id: 44,
        subject: "Test",
        members: ["uz", "pries", "nebalsavo"].map((choice, i) => ({
          mp_id: i + 1000,
          party_at_vote: "ABC",
          name: "MP " + i,
          choice,
        })),
      },
    }),
  );
  await page.goto("/?party=ABC&basis=membership&vote=44");
  await expect(page.getByText("2 / 3")).toBeVisible();
  await expect(page.getByText(/Balsai išsiskyrė/)).toContainText("1 iš 2");
  await page.getByRole("button", { name: /nebalsavo/ }).click();
  await expect(page.getByText("MP 0")).toHaveCount(0);
  await expect(page.getByText("MP 2")).toBeVisible();
  await expect(page.getByText("2 / 3")).toBeVisible();
  await page.route("**/api/mps/1002/card", (route) =>
    route.fulfill({
      json: {
        mp_id: 1002,
        name: "MP 2",
        figures: { listed: 10, voted: 7, participation: 0.7, same: 3, compared: 5, with_fraction: 0.6 },
        votes: [],
        speeches: [],
        interviews: [],
      },
    }),
  );
  await page.getByRole("button", { name: /Veikla/ }).click();
  await expect(page.getByText("70 %")).toBeVisible();
});
