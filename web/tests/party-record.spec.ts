import { expect, type Page, test } from "@playwright/test";

// A made-up party's answers, in the API's shapes. The list itself (list 3) comes
// from the static directory.
const PARTY = "Lietuvos socialdemokratų partija";
const coverage = {
  votes_through: "2026-12-17",
  transcripts_through: "2026-12-17",
  roster_at: "2026-09-23",
  not_on_roster: ["Vardas Pavardė"],
};
const voting = {
  votes: 40,
  listed: 120,
  cast: 90,
  nebalsavo: 30,
  unlisted: 4,
  compared: 25,
  unanimous: 20,
  split: 5,
  tied: 2,
  few: 15,
  kinds: [
    { kind: "standard", votes: 36, uz: 60, pries: 15, susilaike: 5, a: 0, b: 0 },
    { kind: "alternative", votes: 4, uz: 0, pries: 0, susilaike: 1, a: 6, b: 3 },
  ],
  stages: [
    { stage: "Priėmimas", votes: 30 },
    { stage: "none", votes: 10 },
  ],
  coverage,
};
const call = (id: number, more = {}) => ({
  vote_id: id,
  date: "2026-03-10",
  subject: `Klausimas ${id}`,
  formulation: null,
  formulation_a: null,
  formulation_b: null,
  kind: "standard",
  stage: "Priėmimas",
  bill_number: null,
  result: "pritarta",
  source: "https://www.lrs.lt/x",
  listed: 3,
  cast: 2,
  unlisted: 1,
  pattern: "split",
  tied: true,
  choices: { uz: 1, pries: 1, susilaike: 0, a: 0, b: 0, nebalsavo: 1 },
  mp_choice: null,
  other_choice: null,
  ...more,
});
const member = (mp_id: number, name: string, more = {}) => ({
  mp_id,
  name,
  date_from: "2024-11-14",
  date_to: null,
  days: 764,
  held: 100,
  listed: 100,
  cast: 50,
  unlisted: 0,
  transcripts: 20,
  days_untranscribed: 0,
  speeches: 40,
  speeches_unmatched: 0,
  committees: 2,
  committees_now: 1,
  commissions: 0,
  commissions_now: 0,
  ...more,
});

async function open(page: Page, tab: string) {
  const asked: URLSearchParams[] = [];
  await page.route("**/api/party/**", (route) => {
    const url = new URL(route.request().url());
    const at = (key: string) => url.searchParams.get(key);
    expect(at("party")).toBe(PARTY);
    const path = url.pathname.split("/").pop()!;
    if (path === "voting") return route.fulfill({ json: at("q") === "nieko" ? { ...voting, votes: 0 } : voting });
    if (path === "votes") {
      asked.push(url.searchParams);
      const offset = Number(at("offset") ?? 0);
      return route.fulfill({
        json: {
          total: 25,
          items: Array.from({ length: offset ? 5 : 20 }, (_, i) =>
            call(-1 - offset - i, at("mp") ? { mp_choice: "uz", other_choice: at("other") ? "pries" : null } : {}),
          ),
        },
      });
    }
    if (path === "pairs")
      return route.fulfill({
        json: {
          members: [
            { mp_id: 3, name: "Ona Adomė" },
            { mp_id: 1, name: "Jonas Balsys" },
            { mp_id: 2, name: "Rasa Cibė" },
          ],
          pairs: [
            { mp: 1, other: 2, both_voted: 10, same: 9, only_one: 4 },
            { mp: 1, other: 3, both_voted: 200, same: 150, only_one: 20 },
            { mp: 2, other: 3, both_voted: 0, same: 0, only_one: 0 },
          ],
        },
      });
    if (path === "activity")
      return route.fulfill({
        json: {
          coverage,
          members: [
            member(3, "Ona Adomė", { speeches: 5, unlisted: 7, speeches_unmatched: 2 }),
            member(1, "Jonas Balsys", { cast: 90, speeches: 0, days: 22, date_to: "2024-12-05" }),
            member(2, "Rasa Cibė", { listed: 0, cast: 0, unlisted: 3, transcripts: 0, speeches: null }),
          ],
        },
      });
    return route.fulfill({
      json: {
        coverage,
        members: [
          {
            mp_id: 3,
            name: "Ona Adomė",
            elected_via: "list",
            constituency: null,
            date_from: "2024-11-14",
            date_to: null,
            joined_later: false,
            source: "https://www.lrs.lt/ona",
            groups: [
              { abbrev: "A", name: "Pirmoji frakcija", date_from: "2025-01-01", date_to: "2025-02-01" },
              { abbrev: "B", name: "Antroji frakcija", date_from: "2025-02-01", date_to: null },
            ],
          },
          {
            mp_id: 1,
            name: "Jonas Balsys",
            elected_via: "constituency",
            constituency: "Testo",
            date_from: "2026-03-12",
            date_to: "2026-05-01",
            joined_later: true,
            source: null,
            groups: [],
          },
        ],
      },
    });
  });
  await page.route("**/api/votes/*", (route) =>
    route.fulfill({
      json: {
        id: -1,
        members: [
          { mp_id: 3, name: "Ona Adomė", choice: "uz", fraction: null, nominated_by: PARTY },
          { mp_id: 1, name: "Jonas Balsys", choice: "pries", fraction: null, nominated_by: PARTY },
          { mp_id: 9, name: "Kitos Partijos", choice: "uz", fraction: null, nominated_by: "Kita" },
        ],
        fractions: [],
      },
    }),
  );
  await page.route("**/api/mps/*/speeches*", (route) =>
    route.fulfill({
      json: {
        total: 2,
        items: [{ date: "2026-01-01", title: "Stenograma", section: "Klausimas", excerpt: "Žodžiai.", source: "https://e-seimas/1" }],
      },
    }),
  );
  await page.route("**/api/mps/*/positions", (route) =>
    route.fulfill({ json: [{ body: "Audito komitetas", role: "Narė", date_from: "2024-11-19", date_to: "2025-01-01" }] }),
  );
  await page.goto(`/?list=3&tab=${tab}`);
  return asked;
}

const fits = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);

test("every voting total opens its roll calls, and the address keeps them", async ({ page }) => {
  const asked = await open(page, "votes");
  const metrics = page.locator(".metrics a");
  await expect(metrics.nth(0)).toContainText("75 %");
  await expect(metrics.nth(0)).toContainText("90 / 120");
  await expect(metrics.nth(1)).toContainText("20 / 25");
  await expect(metrics.nth(2)).toContainText("5 / 25");
  // A/B votes are added up apart from votes for or against.
  await expect(page.locator(".choices").nth(1)).toContainText("už formuluotę A");
  await expect(page.locator(".choices").nth(1)).not.toContainText("prieš");
  await expect(page.locator(".left-out")).toContainText("30 įrašų „nebalsavo“");
  await expect(page.locator(".left-out")).toContainText("duomenų spraga");
  await expect(page.getByText(/Vardas Pavardė/)).toBeVisible();

  await metrics.nth(2).click();
  await expect(page.locator(".selection")).toContainText("pasirinkimai skyrėsi");
  await expect(page).toHaveURL(/pattern=split/);
  await expect.poll(() => asked.at(-1)?.get("pattern")).toBe("split");
  // A new total replaces the earlier selection.
  await page.locator(".choices").nth(1).getByRole("link", { name: /formuluotę B/ }).click();
  await expect.poll(() => asked.at(-1)?.get("choice")).toBe("b");
  expect(asked.at(-1)?.get("kind")).toBe("alternative");
  expect(asked.at(-1)?.get("pattern")).toBeNull();
  await page.reload();
  await expect(page.locator(".selection")).toContainText("už formuluotę B");
});

test("filters by date, subject and stage, and loads more votes", async ({ page }) => {
  const asked = await open(page, "votes");
  await page.getByLabel("Stadija").selectOption("none");
  await page.getByLabel("Nuo").fill("2025-01-01");
  await page.getByLabel("Klausimas arba projekto numeris").fill("pensijos");
  await expect.poll(() => asked.at(-1)?.get("q")).toBe("pensijos");
  expect(asked.at(-1)?.get("stage")).toBe("none");
  expect(asked.at(-1)?.get("since")).toBe("2025-01-01");
  await expect(page.locator("#roll-calls article")).toHaveCount(20);
  await page.getByRole("button", { name: /Daugiau balsavimų · 5/ }).click();
  await expect(page.locator("#roll-calls article")).toHaveCount(25);
  expect(asked.at(-1)?.get("offset")).toBe("20");
  await page.getByLabel("Klausimas arba projekto numeris").fill("nieko");
  await expect(page.getByText("balsavimų nerasta")).toBeVisible();
  await page.getByRole("button", { name: "Valyti" }).click();
  await expect(page).not.toHaveURL(/stage|since|q=/);
});

test("where members differed: each MP's choice, ties and no party position", async ({ page }) => {
  const asked = await open(page, "differences");
  await expect(page.getByText("nėra oficiali partijos pozicija")).toBeVisible();
  await expect.poll(() => asked.at(-1)?.get("pattern")).toBe("split");
  const row = page.locator("#roll-calls article").first();
  await expect(row).toContainText("lygiosios");
  await expect(row).toContainText("balsavo 2 iš 3 įrašytų");
  await row.getByRole("button", { name: /Kaip balsavo kiekvienas/ }).click();
  await expect(row.locator(".each-member")).toContainText("Ona Adomė");
  await expect(row.locator(".each-member")).not.toContainText("Kitos Partijos");
});

test("pairs show denominators, small samples and pairs that never met", async ({ page }) => {
  const asked = await open(page, "differences&show=pairs");
  const rows = page.locator("tbody tr");
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(0)).toContainText("Ona Adomė – Jonas Balsys");
  await expect(rows.nth(0)).toContainText("75 %");
  await expect(rows.nth(0)).toContainText("150 / 200");
  await expect(rows.nth(1)).toContainText("nėra ko lyginti");
  await expect(rows.nth(2)).toContainText("maža imtis");
  await page.getByLabel("Rikiuoti").selectOption("low");
  await expect(rows.nth(0)).toContainText("75 %");
  await expect(rows.nth(2)).toContainText("nėra ko lyginti"); // never ranked as zero
  await page.getByLabel("Seimo narys").selectOption("2");
  await expect(rows).toHaveCount(2);
  await rows.filter({ hasText: "90 %" }).getByRole("link", { name: "1", exact: true }).click();
  await expect.poll(() => asked.at(-1)?.get("pair")).toBe("different");
  expect([asked.at(-1)?.get("mp"), asked.at(-1)?.get("other")]).toEqual(["2", "1"]);
  await expect(page.locator(".selection")).toContainText("Rasa Cibė – Jonas Balsys · pasirinko skirtingai");
});

test("activity sorts, keeps no data apart from zero, and opens the records", async ({ page }) => {
  const asked = await open(page, "members");
  const rows = page.locator("tbody tr");
  const cibe = rows.filter({ hasText: "Rasa Cibė" });
  await expect(cibe).toContainText("nėra duomenų");
  await expect(cibe).toContainText("įraše nenurodyta: 3");
  await expect(rows.filter({ hasText: "Jonas Balsys" }).locator("td").nth(2)).toHaveText("0");
  const speeches = page.getByRole("columnheader", { name: /^Kalbos/ });
  await speeches.getByRole("button").click();
  await expect(speeches).toHaveAttribute("aria-sort", "descending");
  await expect(rows.nth(0)).toContainText("Ona Adomė");
  await speeches.getByRole("button").click();
  await expect(rows.nth(0)).toContainText("Jonas Balsys");
  await expect(rows.nth(2)).toContainText("Rasa Cibė");

  const ona = rows.filter({ hasText: "Ona Adomė" }).first();
  await ona.getByRole("button", { name: /50 %/ }).click();
  await expect.poll(() => asked.at(-1)?.get("mp")).toBe("3");
  expect(asked.at(-1)?.get("choice")).toBe("cast");
  await page.getByRole("button", { name: /įraše nenurodyta · 7/ }).click();
  await expect.poll(() => asked.at(-1)?.get("choice")).toBe("unlisted");
  await ona.getByRole("button", { name: "5", exact: true }).click();
  await expect(page.locator(".records")).toContainText("Žodžiai.");
  await expect(page.locator(".records")).toContainText("nepriskirtos · 2");
  await page.getByRole("button", { name: "Daugiau kalbų · 1" }).click();
  await expect(page.locator(".records article")).toHaveCount(2);
  await expect(page.getByRole("button", { name: /Daugiau kalbų/ })).toHaveCount(0);
  await ona.getByRole("button", { name: /nebaigta: 1/ }).click();
  await expect(page.locator(".records")).toContainText("2024-11-19 – 2025-01-01");
});

test("mandates and groups are not called party membership", async ({ page }) => {
  await open(page, "mandates&from=-42");
  await expect(page.locator(".notice")).toContainText("ne narystės partijoje istorija");
  await expect(page.locator(".stays li")).toHaveText([/2026-03-12.*mandatas prasidėjo/, /2026-05-01.*mandatas baigėsi/]);
  const ona = page.locator("article").filter({ hasText: "Ona Adomė" });
  await expect(ona).toContainText("frakcija įraše nenurodyta 2024-11-14 – 2024-12-31");
  await expect(ona).toContainText("Antroji frakcija 2025-02-01 – tęsėsi 2026-09-23");
  await expect(page.locator("article").filter({ hasText: "Jonas Balsys" })).toContainText(
    "frakcija įraše nenurodyta 2026-03-12 – 2026-05-01",
  );
  // The vote the reader came from stays one step away, whichever tab is open.
  await page.getByRole("button", { name: "Narių veikla" }).click();
  await expect(page.getByRole("link", { name: /Grįžti į balsavimą/ })).toHaveAttribute("href", "?v=-42");
});

for (const width of [375, 1280])
  test(`the sections fit a ${width} px screen, in English too`, async ({ page }) => {
    await page.setViewportSize({ width, height: 812 });
    await open(page, "votes");
    await page.getByRole("button", { name: "English" }).click();
    await expect(page.getByText("gap in the data")).toBeVisible();
    for (const [tab, seen] of [
      ["Where members differed", "not an official party position"],
      ["MP activity", "no combined score"],
      ["Mandates and groups", "not of party membership"],
    ]) {
      await page.getByRole("button", { name: tab, exact: true }).click();
      await expect(page.getByText(seen)).toBeVisible();
      expect(await fits(page)).toBe(true);
    }
    await page.getByRole("button", { name: "MP activity" }).click();
    await page.getByRole("button", { name: /50 %/ }).first().click();
    const records = await page.locator(".records > td > div").boundingBox();
    expect(records!.width).toBeLessThanOrEqual(width);
    expect(await fits(page)).toBe(true);
  });

test("a failed request says so", async ({ page }) => {
  await page.route("**/api/party/**", (route) => route.fulfill({ status: 500, json: {} }));
  await page.goto("/?list=3&tab=members");
  await expect(page.getByRole("alert")).toBeVisible();
});
