import { expect, test } from "@playwright/test";
import { WELCOME_VIDEO } from "../src/welcome";

// The other tests start as a returning visitor (playwright.config.ts).
test.use({ storageState: { cookies: [], origins: [] } });
test.skip(!WELCOME_VIDEO, "no welcome video is set");

test("the welcome video shows on the first visit only and loads YouTube on a click", async ({ page }) => {
  const youtube: string[] = [];
  await page.route(/youtube|ytimg/, (route) => {
    youtube.push(route.request().url());
    return route.fulfill({ contentType: "text/html", body: "" });
  });
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/?chat=1");
  await expect(page.getByRole("textbox")).toBeVisible();
  const video = page.getByRole("dialog", { name: "Susipažinkite su Seimoteka" });
  await expect(video).toHaveCount(0);

  await page.goto("/");
  await expect(video).toBeVisible();
  expect(youtube).toEqual([]);
  await video.getByRole("button", { name: /Žiūrėti vaizdo įrašą/ }).click();
  await expect(video.locator("iframe")).toHaveAttribute("src", new RegExp(`/embed/${WELCOME_VIDEO}\\?`));
  await expect.poll(() => youtube.length).toBe(1);
  await video.getByRole("button", { name: "Uždaryti vaizdo įrašą" }).click();
  await expect(video).toHaveCount(0);

  await page.reload();
  await expect(page.getByRole("textbox")).toBeVisible();
  await expect(video).toHaveCount(0);
});

test("the page on how it works always has the video", async ({ page }) => {
  await page.route(/youtube|ytimg/, (route) => route.fulfill({ contentType: "text/html", body: "" }));
  for (let visit = 0; visit < 2; visit++) {
    await page.goto("/?p=apie");
    await expect(page.locator("iframe")).toHaveCount(0);
    await page.getByRole("button", { name: /Žiūrėti vaizdo įrašą/ }).click();
    await expect(page.locator("iframe")).toHaveAttribute("src", new RegExp(`/embed/${WELCOME_VIDEO}\\?`));
  }
});
