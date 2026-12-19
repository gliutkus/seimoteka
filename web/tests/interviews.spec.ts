import { expect, type Page, test } from "@playwright/test";
import { readFileSync } from "node:fs";

const lines: { text: string; url: string; fraction?: string }[] = JSON.parse(readFileSync("src/loadingLines.json", "utf-8"));

const ID = "2u6em3f1PoE";
const LIST = [
  {
    video_id: ID,
    title: "Pokalbis apie biudžetą",
    channel: "OpTV",
    published: "2026-09-15",
    duration: 780,
    speakers: [
      { name: "Aidas Gedvilas", mp_id: 47855, seconds: 400 },
      { name: "Rūta Janutienė", mp_id: null, seconds: 200 },
    ],
  },
  { video_id: "aaaaaaaaaaa", title: "Kitas pokalbis", channel: "Delfi", published: "2026-08-01", duration: null, speakers: [{ name: "Algirdas Sysas", mp_id: 7252, seconds: 90 }] },
];
test("visitors can filter episodes and follow old links without fetching transcripts", async ({ page }) => {
  await page.route("**/api/me", (r) => r.fulfill({ status: 503 }));
  await page.route("**/api/interviews", (r) => r.fulfill({ json: LIST }));
  const detailRequests: string[] = [];
  page.on("request", (req) => {
    if (req.url().includes("/api/interviews/")) detailRequests.push(req.url());
  });
  await page.goto("/?p=interviu");
  await page.getByLabel("Kalbantysis").selectOption("Aidas Gedvilas");
  await expect(page.getByText("Kitas pokalbis")).toHaveCount(0);
  const watch = page.getByRole("link", { name: /Žiūrėti YouTube.*biudžetą/ });
  await expect(watch).toHaveAttribute("href", `https://www.youtube.com/watch?v=${ID}`);
  await page.goto(`/?interview=${ID}#t3725`);
  await expect(watch).toHaveAttribute("href", `https://www.youtube.com/watch?v=${ID}&t=3725s`);
  expect(detailRequests).toEqual([]);
});

test("channel, speaker and inclusive publication dates work together", async ({ page }) => {
  await page.route("**/api/me", (r) => r.fulfill({ status: 503 }));
  await page.route("**/api/interviews", (r) => r.fulfill({ json: LIST }));
  await page.goto("/?p=interviu");
  const rows = page.locator(".interviews-list > li");
  await page.getByLabel("Kanalas").selectOption("OpTV");
  await expect(rows).toHaveCount(1);
  await page.getByLabel("Kalbantysis").selectOption("Algirdas Sysas");
  await expect(page.getByText("Pagal pasirinktus filtrus interviu nerasta.")).toBeVisible();
  await page.getByRole("button", { name: "Išvalyti" }).click();
  await expect(rows).toHaveCount(2);
  await page.getByLabel("Data nuo").fill("2026-09-15");
  await expect(rows).toHaveCount(1);
  await page.getByLabel("Data iki").fill("2026-09-15");
  await expect(rows).toContainText(["Pokalbis apie biudžetą"]);
  await page.getByLabel("Data iki").fill("2026-08-01");
  await expect(page.getByText(/Pradžios data/)).toBeVisible();
  await page.getByLabel("Data nuo").fill("");
  await expect(rows).toContainText(["Kitas pokalbis"]);
  await page.setViewportSize({ width: 375, height: 700 });
  expect(await page.locator(".interviews-filter").evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
});

test("episodes paginate by publication date and keep deep links reachable", async ({ page }) => {
  const episodes = Array.from({ length: 22 }, (_, n) => ({
    ...LIST[0], video_id: n === 0 ? ID : String(n).padStart(11, "0"), title: `Episode ${n + 1}`,
    published: n === 21 ? null : `2026-01-${String(n + 1).padStart(2, "0")}`,
  }));
  await page.route("**/api/me", (r) => r.fulfill({ status: 503 }));
  await page.route("**/api/interviews", (r) => r.fulfill({ json: episodes }));
  await page.goto("/?p=interviu");
  const titles = page.locator(".interviews-list h2");
  await expect(titles).toHaveCount(20);
  await expect(titles.first()).toHaveText("Episode 21");
  await page.getByRole("button", { name: /Kitas/ }).click();
  await expect(titles).toHaveText(["Episode 1", "Episode 22"]);
  await expect(page.getByRole("button", { name: /Kitas/ })).toBeDisabled();
  await page.getByLabel("Rikiuoti").selectOption("oldest");
  await expect(titles.first()).toHaveText("Episode 1");
  await page.getByRole("button", { name: /Kitas/ }).click();
  await expect(titles).toHaveText(["Episode 21", "Episode 22"]);
  await page.getByLabel("Data iki").fill("2026-01-03");
  await expect(titles).toHaveCount(3);
  await expect(page.getByRole("navigation", { name: "Interviu puslapiai" })).toHaveCount(0);
  await page.goto(`/?interview=${ID}`);
  await expect(titles).toHaveText(["Episode 1", "Episode 22"]);
  await page.getByRole("button", { name: /Ankstesnis/ }).click();
  await expect(titles).toHaveCount(20);
});

// ------------------------------------------------------------------ the operator

const ACCOUNT = { signed_in: true, is_admin: true, email: "jonas@example.lt", free_questions: 3, free_left: null, providers: [], email_codes: true };
const MPS = ["Aidas Gedvilas", "Algirdas Sysas"];
const OVERVIEW = {
  available: true,
  states: { [ID]: "review", bbbbbbbbbbb: "todo", ccccccccccc: "todo" },
  jobs: [{ video_id: ID, title: "Pokalbis apie biudžetą", channel: "OpTV", published: "2026-09-15", state: "review", people: ["Aidas Gedvilas"], voices: 2, error: null, recheck: false }],
  search: null,
  tally: { run: 12, bar: 300 },
  mps: MPS,
};
const found = (video_id: string, title: string, candidates: string[]) => ({
  video_id, title, candidates, url: `https://www.youtube.com/watch?v=${video_id}`, channel: "OpTV", published: "2026-09-10",
  duration: 600, evidence: "", hosts: [], mentioned: [], transcribed: true,
});
const voice = (n: string, label: string) => ({
  voice: n, label, seconds: 300, share: 0.5, short: false, first: 12, person: null, match: null as object | null,
  samples: [{ start: 12.5, end: 30, text: `Balso ${label} žodžiai` }],
});
const video = () => ({
  ...found(ID, "Pokalbis apie biudžetą", ["Aidas Gedvilas"]),
  state: "review",
  job: {
    people: [{ name: "Aidas Gedvilas", mp_id: 47855 }, { name: "Rūta Janutienė", mp_id: null }],
    voices: [voice("0", "A"), voice("1", "B"), { ...voice("2", "C"), seconds: 1, short: true }],
    unplaced_seconds: 4, round: 0, has_audio: true, listen_again: false, needs_key_consent: false,
    recheck: [], stage: "", steps: [], progress: null as object | null, passages: null as number | null, error: null,
  },
});

async function operator(page: Page) {
  const sent: { path: string; body: unknown }[] = [];
  await page.route("**/api/me", (r) => r.fulfill({ json: ACCOUNT }));
  await page.route("**/api/admin/interviews**", (r) => r.fulfill({ json: OVERVIEW }));
  await page.route("**/api/admin/interviews/*/suggestions", (r) => r.fulfill({ json: {} }));
  await page.route("**/api/admin/interviews/recurring", (r) => r.fulfill({ json: [] }));
  await page.route("**/api/admin/interviews/videos", (r) =>
    r.fulfill({ json: [found("bbbbbbbbbbb", "Laukiantis įrašas", ["Algirdas Sysas"]), found("ccccccccccc", "Be Seimo nario", [])] }),
  );
  await page.route("**/api/admin/interviews/prepare", (r) => {
    sent.push({ path: "prepare", body: r.request().postDataJSON() });
    return r.fulfill({ status: 202, json: { started: 1 } });
  });
  return sent;
}

test("the operator sees what waits and prepares found videos", async ({ page }) => {
  const sent = await operator(page);
  await page.goto("/?p=review");
  await expect(page.getByRole("link", { name: "Pokalbis apie biudžetą" })).toHaveAttribute("href", `?p=review&video=${ID}`);
  await expect(page.getByText("12 of 300 in a row")).toBeVisible();
  // A video naming no MP cannot be prepared in one click.
  await expect(page.getByLabel("Select: Be Seimo nario")).toHaveCount(0);
  await page.getByLabel("Select: Laukiantis įrašas").check();
  await page.getByRole("button", { name: "Prepare the 1 selected" }).click();
  await expect.poll(() => sent).toEqual([{ path: "prepare", body: { video_ids: ["bbbbbbbbbbb"] } }]);
});

test("voices are named one by one, and a disagreement asks for another listen", async ({ page }) => {
  await operator(page);
  const now = video();
  const answers: unknown[] = [];
  await page.route(`**/api/admin/interviews/${ID}`, (r) => r.fulfill({ json: now }));
  await page.route(`**/api/admin/interviews/${ID}/voices`, (r) => {
    answers.push(r.request().postDataJSON());
    if (answers.length === 1) {
      now.job.listen_again = true;
      now.job.voices[0].match = { named: "Algirdas Sysas", host: null, closest: [["Algirdas Sysas", 0.71]] };
    } else {
      now.state = "loaded";
      now.job.passages = 21;
      now.job.listen_again = false;
    }
    return r.fulfill({ json: now });
  });
  await page.goto(`/?p=review&video=${ID}`);
  const load = page.getByRole("button", { name: "Add to the knowledge base" });
  await expect(page.locator("audio").first()).toHaveAttribute("src", `/api/admin/interviews/${ID}/clip?start=12.5&end=30`);
  await expect(page.getByText("Voice matching")).toHaveCount(0);
  await page.getByLabel("I listened").check();
  await page.getByLabel("Whose voice is A?").selectOption("Aidas Gedvilas (MP)");
  // A scrap of speech is not asked about.
  await expect(page.getByText("Still to answer: B", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Whose voice is C?")).toHaveCount(0);
  await expect(load).toBeDisabled();
  await page.getByLabel("Whose voice is B?").selectOption({ label: "I do not know / someone else: leave unnamed" });
  await load.click();
  await expect(page.getByRole("alert")).toContainText("Please listen again");
  await expect(page.getByText("suggests Algirdas Sysas.")).toBeVisible();
  // The second listen has to be confirmed too; the answers stay.
  await expect(load).toBeDisabled();
  await page.getByLabel("I listened").check();
  await load.click();
  await expect(page.getByText("In the knowledge base: 21 passages")).toBeVisible();
  expect(answers[1]).toEqual({ voices: { "0": 0, "1": null, "2": null }, allow_unlimited: false });
});

test("nobody else is shown the review", async ({ page }) => {
  let asked = false;
  await page.route("**/api/me", (r) => r.fulfill({ json: { ...ACCOUNT, is_admin: false } }));
  await page.route("**/api/admin/**", (r) => {
    asked = true;
    return r.fulfill({ status: 403, json: { detail: "admin_only" } });
  });
  await page.goto("/?p=review");
  await expect(page.getByText("This page is for administrators and voice reviewers.")).toBeVisible();
  expect(asked).toBe(false);
});

test("a reviewer saves names without video or publication controls", async ({ page }) => {
  await operator(page);
  await page.route("**/api/me", (r) => r.fulfill({ json: { ...ACCOUNT, is_admin: false, is_reviewer: true } }));
  await page.route(`**/api/admin/interviews/${ID}`, (r) => r.fulfill({ json: video() }));
  await page.route(`**/api/admin/interviews/${ID}/names`, (r) => r.fulfill({ status: 204 }));
  await page.goto("/?p=review");
  await expect(page.getByText("Prepared interviews")).toBeVisible();
  await expect(page.getByText("Statistics")).toHaveCount(0);
  await page.getByRole("link", { name: "Pokalbis apie biudžetą" }).click();
  await page.getByLabel("Whose voice is A?").selectOption("Aidas Gedvilas (MP)");
  await page.getByLabel("Whose voice is B?").selectOption("Aidas Gedvilas (MP)");
  await page.getByLabel("I listened").check();
  await expect(page.getByText(/Split again|Delete this work|Add to the knowledge base/)).toHaveCount(0);
  await page.getByRole("button", { name: "Save names" }).click();
  await expect(page.getByText("Names saved for administrator approval.")).toBeVisible();
});

test("Add capitalizes typed names and preserves roster spelling", async ({ page }) => {
  await operator(page);
  const now = video();
  await page.route(`**/api/admin/interviews/${ID}`, (r) => r.fulfill({ json: now }));
  await page.route(`**/api/admin/interviews/${ID}/people`, (r) => {
    now.job.people.push({ name: r.request().postDataJSON().name, mp_id: null });
    return r.fulfill({ json: now });
  });
  await page.goto(`/?p=review&video=${ID}`);
  for (const [typed, expected] of [
    ["  aušra   jurgauskaitė ", "Aušra Jurgauskaitė"],
    ["rūta žukaitė-ŠIMKIENĖ", "Rūta Žukaitė-Šimkienė"],
    ["algirdas sysas", "Algirdas Sysas"],
  ]) {
    await page.getByLabel(/Someone missing/).fill(typed);
    await page.getByRole("button", { name: "Add", exact: true }).click();
    await expect(page.locator(".review-people")).toContainText(expected);
  }
});

test("suggestions preselect a host and an unlisted MP but manual choices win", async ({ page }) => {
  await operator(page);
  const now = video();
  const path = `**/api/admin/interviews/${ID}`;
  await page.route(path, (r) => r.fulfill({ json: now }));
  await page.route(path + "/suggestions", (r) => r.fulfill({ json: { "0": "Algirdas Sysas", "1": "Rūta Janutienė" } }));
  const posted: unknown[] = [];
  await page.route(path + "/voices", (r) => {
    posted.push(r.request().postDataJSON());
    return r.fulfill({ json: now });
  });
  await page.goto(`/?p=review&video=${ID}`);
  await expect(page.getByLabel("Whose voice is A?").locator("option:checked")).toHaveText("Algirdas Sysas");
  const host = page.getByLabel("Whose voice is B?");
  await expect(host.locator("option:checked")).toHaveText("Rūta Janutienė");
  const load = page.getByRole("button", { name: "Add to the knowledge base" });
  await expect(load).toBeDisabled();
  expect(posted).toEqual([]);
  await host.selectOption("nobody");
  await page.getByLabel("I listened").check();
  await load.click();
  await expect.poll(() => posted).toEqual([{voices: {"0": null, "1": null, "2": null}, accepted: {"0": "Algirdas Sysas"}, allow_unlimited: false}]);
});

test("sourced lines change while a video is worked on, and stay under the pointer", async ({ page }) => {
  await page.clock.install();
  await operator(page);
  const now = {
    ...video(),
    state: "loading",
  };
  now.job.steps = [{ name: "loading", started: "2026-12-19T20:00:00Z", finished: null }] as never[];
  now.job.stage = "embedding passages";
  now.job.progress = { done: 3, total: 4 };
  await page.route(`**/api/admin/interviews/${ID}`, (r) => r.fulfill({ json: now }));
  await page.goto(`/?p=review&video=${ID}`);
  const line = page.locator(".loading-lines blockquote");
  const first = await line.innerText();
  await expect(page.locator(".loading-lines a")).toHaveAttribute("href", /^https:\/\/(e-seimas\.lrs\.lt|lt\.wikisource\.org)\//);
  await page.clock.runFor(5000);
  await expect(line).not.toHaveText(first);
  const second = await line.innerText();
  await line.hover();
  await page.clock.runFor(11000);
  expect(await line.innerText()).toBe(second);
  await page.mouse.move(0, 0);
  await page.clock.runFor(5000);
  expect(await line.innerText()).not.toBe(second);
});

test("every parliamentary group has the same number of loading lines", () => {
  const groups: Record<string, number> = {};
  for (const line of lines) if (line.fraction) groups[line.fraction] = (groups[line.fraction] ?? 0) + 1;
  expect(Object.keys(groups)).toHaveLength(7);
  expect(new Set(Object.values(groups)).size).toBe(1);
  expect(new Set(lines.map((l) => l.text)).size).toBe(lines.length);
});
