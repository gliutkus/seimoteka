import { expect, test } from "@playwright/test";

const claim = (lt: string, source = 0, text = "dėl šio nutarimo priėmimo") => ({
  lt,
  en: `EN ${lt}`,
  quotes: [{ source, text }],
});
const vote = {
  id: 42,
  subject: "Projektas",
  voted_at: "2026-10-10",
  kind: "standard",
  total_for: 1,
  total_against: 0,
  total_abstain: 0,
  fractions: [],
  members: [],
  explanation: {
    summary: claim("Nutarta atlikti auditą."),
    proposal: [claim("Siūlyta patikrinti.")],
    effect: [],
    voting_for: claim("Balsas už reiškė auditą."),
    voting_against: null,
    next: [],
    supporters: [],
    critics: [claim("Trūksta specialistų.", 3, "neturi specialistų šitam tyrimui")],
    sources: [
      { id: 0, kind: "vote", title: "Balsavimo rezultatai", date: "2026-10-10", url: "https://www.lrs.lt/v" },
      {
        id: 3, kind: "debate", title: "Stenograma", date: "2026-10-10", url: "https://e-seimas.lrs.lt/s",
        speaker: "O. TESTĖ", mp_id: 11, fraction: "F", choice: "susilaike",
      },
    ],
    gaps: ["draft_stenogram", "no_supporters"],
    written_at: "2026-12-19",
    reviewed: false,
  },
};

const open = async (page: import("@playwright/test").Page, json: object) => {
  await page.route("**/api/votes/42", (route) => route.fulfill({ json }));
  await page.goto("/?v=42");
};

test("the explanation shows its sources, speakers and gaps", async ({ page }) => {
  await open(page, vote);
  await expect(page.getByRole("link", { name: /Paaiškinimas ir argumentai/ })).toHaveAttribute("href", "#explanation");
  const box = page.getByRole("region", { name: "Ką reiškia šis balsavimas?" });
  await expect(box).toContainText("Nutarta atlikti auditą.");
  await expect(box.getByText("O. TESTĖ", { exact: true })).toBeVisible();
  await expect(box).toContainText("F · šiame balsavime: susilaikė");
  await expect(box).toContainText("neradome argumentų už");
  await expect(box).toContainText("dar neperžiūrėjo");
  await expect(box.getByRole("heading", { name: "Kas toliau" })).toHaveCount(0);
  const quote = box.getByText("neturi specialistų šitam tyrimui");
  await expect(quote).toBeHidden();
  await box.getByText("Šaltinis", { exact: true }).last().click();
  await expect(quote).toBeVisible();
  await expect(box.getByRole("link", { name: "Stenograma" })).toHaveAttribute("href", "https://e-seimas.lrs.lt/s");
});

test("a vote without an explanation shows none", async ({ page }) => {
  await open(page, { ...vote, formulation: "dėl 3 straipsnio pataisos", explanation: null });
  await expect(page.getByText("dėl 3 straipsnio pataisos")).toBeVisible();
  await expect(page.getByText(/paaiškinimas dar neparengtas/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Projektas" })).toBeVisible();
  await expect(page.getByText("Ką reiškia šis balsavimas?")).toHaveCount(0);
});

test("the proposal, effects and both sides are visible without expanding anything", async ({ page }) => {
  await open(page, { ...vote, explanation: {
    ...vote.explanation,
    supporters: [claim("Auditas padėtų įvertinti riziką.")],
    effect: [claim("Bus vertinamas saugumas.")],
    gaps: [],
  } });
  for (const width of [375, 1280]) {
    await page.setViewportSize({ width, height: 812 });
    for (const text of ["Siūlyta patikrinti.", "Bus vertinamas saugumas.", "Auditas padėtų įvertinti riziką.", "Trūksta specialistų."]) {
      await expect(page.getByText(text, { exact: true })).toBeVisible();
    }
  }
});
