import { expect, type Page, test } from "@playwright/test";

const ACCOUNT = {
  signed_in: true,
  is_admin: true,
  email: "jonas@example.lt",
  free_questions: 3,
  free_left: null,
  providers: [],
  email_codes: true,
};
const STATS = {
  totals: { views: 120, arrivals: 70, phone_views: 60, questions: 40, cost_usd: 0.2, failed: 1, accounts: 9, new_accounts: 4, free_browsers: 20, free_used_up: 6, useful: 9, not_useful: 3 },
  before: { views: 100, arrivals: 70, questions: 0, failed: 0, cost_usd: 0.1 },
  days: Array.from({ length: 30 }, (_, i) => ({ day: `2026-11-${String(i + 1).padStart(2, "0")}`, views: i % 9, questions: i % 4, failed: i % 7 === 3 ? 1 : 0, cost_usd: (i % 4) * 0.005, median_ms: i % 4 ? 5000 + 200 * i : null, accounts: i % 5 === 0 ? 2 : 0 })),
  hours: Array.from({ length: 60 }, (_, i) => ({ weekday: 1 + (i % 7), hour: 7 + ((i * 5) % 17), views: 1 + ((i * 3) % 11), questions: i % 3 })),
  budget: { spent_usd: 0.5, limit_usd: 2 },
  lengths: [{ name: "1", count: 15 }, { name: "2", count: 3 }, { name: "3-5", count: 2 }],
  searches: { questions: 14, nothing_found: 2, words_only: 1 },
  documents: [{ doc_type: "stenogram", title: "Rytinio posėdžio stenograma", url: "https://www.lrs.lt/x", count: 6 }],
  models: [{ model: "openai/gpt-6-luna", fallback: false, calls: 80, failed: 1, input_tokens: 420000, output_tokens: 9000, cost_usd: 0.18 }, { model: "anthropic/claude-haiku-5.5", fallback: true, calls: 1, failed: 0, input_tokens: 5000, output_tokens: 120, cost_usd: 0.02 }],
  counted: [
    { kind: "refused", name: "sign_in", count: 8 },
    { kind: "refused", name: "daily_limit", count: 2 },
    { kind: "action", name: "source_opened", count: 31 },
    { kind: "signin", name: "opened", count: 3 },
    { kind: "signin", name: "opened_used_up", count: 6 },
    { kind: "signin", name: "google", count: 4 },
    { kind: "error", name: "browser:vote", count: 1 },
    { kind: "error", name: "api:/api/votes/{vote_id}", count: 1 },
    { kind: "load", name: "under_1", count: 90 },
    { kind: "load", name: "over_4", count: 4 },
  ],
  campaigns: [{ name: "naujienlaiskis", count: 11 }],
  rated_down: [{ turn_id: "7d0c2f0e-0000-4000-8000-000000000001", rated_at: "2026-12-19T10:00:00Z", question: "Kas siūlė mokesčius?", reason: "incomplete" }],
  freshness: { last_vote: "2026-12-18", last_stenogram: "2026-12-17", passages: 73496, not_embedded: 12, indexed_at: "2026-12-18T10:00:00Z" },
  pages: [{ page: "home", views: 80, seconds: 95 }, { page: "vote", views: 40, seconds: null }],
  steps: [{ from_page: "home", page: "vote", count: 25 }],
  sources: [{ name: "www.google.com", count: 50 }, { name: "", count: 20 }],
  links_out: [{ name: "www.lrs.lt", count: 12 }],
  items: [{ page: "mp", item: "3", name: "Rima Baškienė", count: 7 }],
  kinds: [{ name: "voting_record", count: 30 }, { name: "guard:judgement", count: 2 }],
  endings: [{ name: "answered", count: 38 }, { name: "failed", count: 2 }],
  turn_ms: [6400, 14200],
  timings: [{ step: "model:answer", count: 80, median_ms: 2100, p95_ms: 5200, failed: 1, cost_usd: 0.03 }, { step: "check:question", count: 40, median_ms: 16, p95_ms: 30, failed: 0, cost_usd: 0 }],
  questions: [
    { asked_at: "2026-12-19T10:00:00Z", question: "Kaip balsavo Rima Baškienė?", tools: ["voting_record"], cost_usd: 0.002, seconds: 6.4, status: "answered", error: null },
    { asked_at: "2026-12-19T09:00:00Z", question: "Ką sakė Seimas?", tools: [], cost_usd: null, seconds: 60, status: "failed", error: "TimeoutError: the provider" },
  ],
};

test("the operator sees what was opened and asked", async ({ page }) => {
  await page.route("**/api/me", (r) => r.fulfill({ json: ACCOUNT }));
  const asked: string[] = [];
  await page.route("**/api/admin/stats?*", (r) => {
    asked.push(new URL(r.request().url()).searchParams.get("days")!);
    return r.fulfill({ json: STATS });
  });
  await page.goto("/?p=apie");
  await page.getByLabel("Paskyra · Prisijungta: Jonas").click();
  await page.getByRole("link", { name: "Statistika" }).click();
  await expect(page.getByText("Start page → Vote")).toBeVisible();
  await expect(page.getByText("www.google.com")).toBeVisible();
  await expect(page.getByRole("cell", { name: "1 min 35 s" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Rima Baškienė" })).toHaveAttribute("href", "?mp=3");
  await expect(page.getByText("Refused: judgement")).toBeVisible();
  await expect(page.getByText("one in twenty longer than 14.2 s")).toBeVisible();
  await expect(page.getByRole("cell", { name: "Injection check of the question" })).toBeVisible();
  await expect(page.getByText("Failed: TimeoutError: the provider")).toBeVisible();
  await expect(page.getByText("60 on a phone")).toHaveCount(0);
  await expect(page.getByText("50% on a phone · +20% on the 30 days before")).toBeVisible();
  await expect(page.getByText("25% of the $2.00 limit")).toBeVisible();
  await expect(page.getByText("of 12 rated answers")).toBeVisible();
  await expect(page.getByText("Daily spending limit reached")).toBeVisible();
  await expect(page.getByText("naujienlaiskis")).toBeVisible();
  await expect(page.getByText("Server: /api/votes/{vote_id}")).toBeVisible();
  await expect(page.getByRole("cell", { name: "anthropic/claude-haiku-5.5 (fallback)" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Kas siūlė mokesčius?" })).toHaveAttribute("href", /^\?t=7d0c/);
  await page.setViewportSize({ width: 375, height: 812 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.getByRole("button", { name: "7 days" }).click();
  await expect.poll(() => asked.at(-1)).toBe("7");
});

test("nobody else is shown statistics", async ({ page }) => {
  await page.route("**/api/me", (r) => r.fulfill({ json: { ...ACCOUNT, is_admin: false } }));
  await page.goto("/?p=admin");
  await expect(page.getByText("This page is for the operator.")).toBeVisible();
});

async function counted(page: Page, signals: object) {
  // Playwright's browser says it is automated, which is never counted.
  await page.addInitScript((s) => {
    const all = { webdriver: false, doNotTrack: null, globalPrivacyControl: false, ...s };
    for (const [name, value] of Object.entries(all)) Object.defineProperty(navigator, name, { get: () => value });
  }, signals);
  const sent: { path: string; body: Record<string, unknown> }[] = [];
  await page.route("**/api/views**", (r) => {
    sent.push({ path: new URL(r.request().url()).pathname, body: r.request().postDataJSON() });
    return r.fulfill({ status: 204 });
  });
  await page.route("**/api/me", (r) => r.fulfill({ status: 503 }));
  return sent;
}

test("a page is counted by its kind, with where it was opened from and how long it was read", async ({ page }) => {
  const sent = await counted(page, {});
  await page.goto("/", { referer: "https://www.google.com/search?q=seimas" });
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0].body).toMatchObject({ page: "home", source: "www.google.com", phone: false });
  await page.waitForTimeout(1100);
  await page.getByRole("button", { name: "Užduoti savo klausimą" }).click();
  await expect.poll(() => sent.length).toBe(3);
  expect(sent[1].path).toBe(`/api/views/${sent[0].body.id}/seconds`);
  expect(sent[1].body.seconds).toBeGreaterThanOrEqual(1);
  expect(sent[2].body).toMatchObject({ page: "chat", from_page: "home" });
  await page.getByRole("link", { name: "Kaip tai veikia" }).first().click();
  await expect.poll(() => sent.at(-1)!.body).toMatchObject({ page: "about", from_page: "chat" });
  expect(await page.context().cookies()).toEqual([]);
});

test("a tagged link, the language switch and the loading time are counted", async ({ page }) => {
  const sent = await counted(page, {});
  const happenings: Record<string, string>[] = [];
  await page.route("**/api/happenings", (r) => {
    happenings.push(r.request().postDataJSON());
    return r.fulfill({ status: 204 });
  });
  await page.goto("/?p=apie&utm_campaign=Naujienlaiskis");
  await expect.poll(() => sent[0]?.body).toMatchObject({ page: "about", campaign: "naujienlaiskis" });
  await expect.poll(() => happenings.map((h) => h.kind)).toEqual(["load"]);
  await page.getByRole("button", { name: "English" }).click();
  await expect.poll(() => happenings.at(-1)).toEqual({ kind: "action", name: "language_en" });
  await page.evaluate(() => void Promise.reject(new Error("Jonas")));
  await expect.poll(() => happenings.at(-1)).toEqual({ kind: "error", name: "browser:about" });
});

test("a browser that asks not to be tracked is not", async ({ page }) => {
  const sent = await counted(page, { globalPrivacyControl: true });
  await page.goto("/");
  await expect(page.locator(".home")).toBeVisible();
  await page.waitForTimeout(500);
  expect(sent).toEqual([]);
});

test("the operator grants and revokes voice review", async ({ page }) => {
  await page.route("**/api/me", (r) => r.fulfill({ json: ACCOUNT }));
  await page.route("**/api/admin/stats?*", (r) => r.fulfill({ json: STATS }));
  let reviewers: string[] = [];
  await page.route("**/api/admin/reviewers", (r) => {
    if (r.request().method() === "GET") return r.fulfill({ json: reviewers });
    const { email, enabled } = r.request().postDataJSON();
    reviewers = enabled ? [email] : [];
    return r.fulfill({ status: 204 });
  });
  await page.goto("/?p=admin");
  await page.getByText("Voice reviewers").click();
  await page.getByLabel("Account email").fill("review@example.lt");
  await page.getByText("Grant access").click();
  await expect(page.getByText("review@example.lt")).toBeVisible();
  await page.getByText("Revoke access").click();
  await expect(page.getByText("Access revoked.")).toBeVisible();
  await expect(page.getByText("review@example.lt")).toHaveCount(0);
});

test("admin can inspect fingerprint gaps separately from reviewed minutes", async ({ page }) => {
  await page.route("**/api/me", (r) => r.fulfill({ json: ACCOUNT }));
  await page.route("**/api/admin/stats?*", (r) => r.fulfill({ json: STATS }));
  await page.route("**/api/admin/interviews/voice-coverage", (r) => r.fulfill({ json: {
    target_sittings: 3, run: 33, bar: 300, right: 14, miss: 1, quiet: 18, wrong: 0,
    members: [
      { mp_id: 1, name: "Rūta Testė", sitting_seconds: 65, sittings: 1, interview_seconds: 182, interviews: 1, ready: true },
      { mp_id: 2, name: "Jonas Testas", sitting_seconds: 0, sittings: 0, interview_seconds: 0, interviews: 0, ready: false, mandate_ended: true },
    ],
  } }));
  await page.goto("/?p=admin");
  const box = page.locator(".voice-progress");
  await expect(box).toContainText("267 more");
  await box.getByText("Minutes and next steps by MP").click();
  const rows = box.locator("tbody tr");
  await expect(rows.first()).toContainText("Mandate ended");
  await box.getByLabel("Search MPs").fill("ruta");
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText(["1 min 5 s"]);
  await expect(rows).toContainText(["3 min 2 s"]);
  await expect(rows).toContainText(["2 more sittings"]);
  await box.getByLabel("Search MPs").clear();
  await box.getByLabel("Voice coverage", { exact: true }).selectOption("missing");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("Needs a sitting sample");
  await page.setViewportSize({ width: 375, height: 812 });
  expect(await box.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
});
