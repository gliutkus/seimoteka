import { test, expect, type Page } from "@playwright/test";

const PARTY = "Lietuvos socialdemokratų partija";
const signer = (name: string, mp_id: number | null, capacity = "member", role = "Seimo nariai", withdrawn = false) => ({
  name,
  mp_id,
  nominated_by: mp_id ? PARTY : null,
  capacity,
  role,
  withdrawn,
});
const text = (number: string, signers: object[], statement = "named", unnamed_role: string | null = null) => ({
  number,
  first_considered: "2026-03-10",
  url: `https://e-seimas.lrs.lt/portal/legalAct/lt/TAP/${number}`,
  statement,
  unnamed_role,
  signers,
});
const coverage = {
  projects: 2049,
  with_text: 1757,
  named: 842,
  members_unnamed: 127,
  not_stated: 788,
  unmatched_signatures: 92,
  last_text: "2026-09-10",
  last_agenda: "2026-09-22",
  last_vote: "2026-12-17",
};
const item = {
  project: "XVP-238",
  title: "Miškų įstatymo 5 straipsnio pakeitimo įstatymo projektas",
  kind: "amendment",
  first_considered: "2026-03-10",
  earlier_term: false,
  progress: { stage: "Priėmimas", day: "2026-06-04" },
  decision: {
    outcome: "adopted",
    day: "2026-06-04",
    vote_id: -59000,
    motion: "dėl šio įstatymo priėmimo",
    result: "pritarta",
    has_page: true,
  },
  texts: [
    text("XVP-238", [
      signer("Pirma Narė", 1),
      signer("Antras Narys", 2),
      signer("Trečias Narys", 3),
      signer("Ketvirtas Narys", 4),
      signer("Buvęs Narys", null),
    ]),
    text("XVP-238(2)", [signer("Antras Narys", 2, "body", "Kaimo reikalų komiteto pirmininkas")]),
  ],
};
const open = {
  ...item,
  project: "XVP-300",
  title: "Seimo nutarimo projektas",
  kind: "resolution",
  progress: null,
  decision: null,
  texts: [text("XVP-300(2)", [signer("Pirma Narė", 1, "member", "Seimo narė")]), text("XVP-300(3)", [], "blank", "Seimo nariai")],
};

/** Answers the endpoint and keeps the queries it was asked. */
async function serve(page: Page, body: object) {
  const asked: URLSearchParams[] = [];
  await page.route("**/api/projects?*", (route) => {
    asked.push(new URL(route.request().url()).searchParams);
    return route.fulfill({ json: body });
  });
  return asked;
}

for (const width of [375, 1280])
  test(`projects name their signers, progress, outcome and sources at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const asked = await serve(page, { total: 2, outcomes: { adopted: 1, not_recorded: 1 }, items: [item, open], coverage });
    await page.goto("/?list=3");
    const party = await page.locator("h1").innerText();
    await page.getByRole("button", { name: "Projektai", exact: true }).click();
    const first = page.locator(".projects article").first();
    await expect(first).toContainText("XVP-238");
    expect(asked[0].get("party")).toBe(party);
    expect(asked[0].get("capacity")).toBe("member");
    await expect(page.getByRole("status")).toContainText("2");

    await expect(first.locator("dl")).toContainText("Pasirašė (5)");
    await expect(first.locator("dl")).toContainText("ir dar 1");
    await expect(first.getByRole("link", { name: "Pirma Narė" }).first()).toHaveAttribute("href", "?mp=1");
    await expect(first.locator("dl")).toContainText("Priėmimas, 2026-06-04");
    await expect(first.locator("dl")).toContainText("Priimtas, 2026-06-04");
    await expect(first.getByRole("link", { name: /Balsavimas/ })).toHaveAttribute("href", "?v=-59000");
    // The original's signers and the committee's revision stay with their own texts.
    await first.locator("summary").click();
    const texts = first.locator("li");
    await expect(texts.nth(0)).toContainText("Buvęs Narys (nesusieta su Seimo nariu)");
    await expect(texts.nth(1)).toContainText("Kaimo reikalų komiteto pirmininkas: Antras Narys");
    await expect(texts.nth(1).getByRole("link").first()).toHaveAttribute("href", /e-seimas\.lrs\.lt/);

    const second = page.locator(".projects article").nth(1);
    await expect(second.locator("dl")).toContainText("Pagal redakciją XVP-300(2), ne pirminį tekstą");
    await expect(second.locator("dd").nth(2)).toHaveText("neužfiksuotas");
    await expect(second.locator("dd").nth(3)).toHaveText("neužfiksuota");
    await second.locator("summary").click();
    await expect(second.locator("li").nth(1)).toContainText("vardai nenurodyti");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });

test("filters and the search box ask the API, and coverage limits are shown in both languages", async ({ page }) => {
  const asked = await serve(page, { total: 1, outcomes: { adopted: 1 }, items: [item], coverage });
  await page.goto("/?list=3");
  await page.getByRole("button", { name: "Projektai", exact: true }).click();
  await expect(page.locator(".coverage")).toContainText("tekstai iki 2026-09-10");
  await expect(page.locator(".projects")).toContainText("Tai nėra partijos narystė");
  await page.getByRole("combobox", { name: "Kaip pateikta" }).selectOption("body");
  await page.getByRole("combobox", { name: "Rūšis" }).selectOption("amendment");
  await page.getByRole("combobox", { name: "Baigtis" }).selectOption("adopted");
  await page.getByRole("searchbox").fill("miškų");
  await expect
    .poll(() => Object.fromEntries(asked[asked.length - 1]))
    .toMatchObject({ capacity: "body", kind: "amendment", outcome: "adopted", q: "miškų" });
  await page.getByRole("button", { name: "English" }).click();
  await expect(page.locator(".coverage")).toContainText("Coverage is incomplete");
  await expect(page.locator(".projects")).toContainText("This is not party membership");
  await expect(page.locator(".projects article").first()).toContainText("Adoption, 2026-06-04");
});

test("a list is not shown under filters it does not answer", async ({ page }) => {
  await page.route("**/api/projects?*", async (route) => {
    if (route.request().url().includes("capacity=body")) return; // never answered
    await route.fulfill({ json: { total: 1, outcomes: { adopted: 1 }, items: [item], coverage } });
  });
  await page.goto("/?list=3");
  await page.getByRole("button", { name: "Projektai", exact: true }).click();
  await expect(page.locator(".projects article")).toHaveCount(1);
  await page.getByRole("combobox", { name: "Kaip pateikta" }).selectOption("body");
  await expect(page.locator(".projects article")).toHaveCount(0);
  await expect(page.locator(".projects")).toContainText("Kraunama");
});

test("data not loaded and a failed request are not shown as zero projects", async ({ page }) => {
  const none = { ...coverage, named: 0, members_unnamed: 0, not_stated: 0 };
  await serve(page, { total: 0, outcomes: {}, items: [], coverage: none });
  await page.goto("/?list=3");
  await page.getByRole("button", { name: "Projektai", exact: true }).click();
  await expect(page.locator(".projects")).toContainText("dar neįkelti");
  await expect(page.getByRole("status")).toHaveCount(0);
  await page.route("**/api/projects?*", (route) => route.fulfill({ status: 500 }));
  await page.reload();
  await page.getByRole("button", { name: "Projektai", exact: true }).click();
  await expect(page.locator(".projects").getByRole("alert")).toBeVisible();
});
