import { expect, type Page, test } from "@playwright/test";
import { readFileSync } from "node:fs";

const lines: { text: string; url: string; fraction?: string }[] = JSON.parse(
  readFileSync("src/loadingLines.json", "utf-8"),
);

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
  {
    video_id: "aaaaaaaaaaa",
    title: "Kitas pokalbis",
    channel: "Delfi",
    published: "2026-08-01",
    duration: null,
    speakers: [{ name: "Algirdas Sysas", mp_id: 7252, seconds: 90 }],
  },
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
    ...LIST[0],
    video_id: n === 0 ? ID : String(n).padStart(11, "0"),
    title: `Episode ${n + 1}`,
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

const ACCOUNT = {
  signed_in: true,
  is_admin: true,
  email: "jonas@example.lt",
  free_questions: 3,
  free_left: null,
  providers: [],
  email_codes: true,
};
const MPS = ["Aidas Gedvilas", "Algirdas Sysas"];
const OVERVIEW = {
  available: true,
  states: { [ID]: "review", bbbbbbbbbbb: "todo", ccccccccccc: "todo" },
  jobs: [
    {
      video_id: ID,
      title: "Pokalbis apie biudžetą",
      channel: "OpTV",
      published: "2026-09-15",
      state: "review",
      people: ["Aidas Gedvilas"],
      voices: 2,
      error: null,
      recheck: false,
    },
  ],
  search: null,
  tally: { run: 12, bar: 300 },
  mps: MPS,
};
const found = (video_id: string, title: string, candidates: string[]) => ({
  video_id,
  title,
  candidates,
  url: `https://www.youtube.com/watch?v=${video_id}`,
  channel: "OpTV",
  published: "2026-09-10",
  duration: 600,
  evidence: "",
  hosts: [],
  mentioned: [],
  transcribed: true,
});
const voice = (n: string, label: string) => ({
  voice: n,
  label,
  seconds: 300,
  share: 0.5,
  short: false,
  first: 12,
  person: null,
  match: null as object | null,
  samples: [{ start: 12.5, end: 30, text: `Balso ${label} žodžiai` }],
});
const video = () => ({
  ...found(ID, "Pokalbis apie biudžetą", ["Aidas Gedvilas"]),
  state: "review",
  job: {
    people: [
      { name: "Aidas Gedvilas", mp_id: 47855 },
      { name: "Rūta Janutienė", mp_id: null },
    ],
    voices: [voice("0", "A"), voice("1", "B"), { ...voice("2", "C"), seconds: 1, short: true }],
    unplaced_seconds: 4,
    round: 0,
    has_audio: true,
    listen_again: false,
    needs_key_consent: false,
    recheck: [],
    stage: "",
    steps: [],
    progress: null as object | null,
    passages: null as number | null,
    error: null,
  },
});

async function operator(page: Page) {
  const sent: { path: string; body: unknown }[] = [];
  await page.route("**/api/me", (r) => r.fulfill({ json: ACCOUNT }));
  await page.route("**/api/admin/interviews**", (r) => r.fulfill({ json: OVERVIEW }));
  await page.route("**/api/admin/interviews/*/suggestions", (r) => r.fulfill({ json: {} }));
  await page.route("**/api/admin/interviews/publish", (r) => r.fulfill({ status: 404, json: { detail: "none" } }));
  await page.route("**/api/admin/interviews/server", (r) => r.fulfill({ status: 404, json: { detail: "none" } }));
  await page.route("**/api/admin/interviews/activity", (r) => r.fulfill({ status: 404, json: { detail: "none" } }));
  await page.route("**/api/admin/interviews/recurring", (r) => r.fulfill({ json: [] }));
  await page.route("**/api/admin/interviews/videos", (r) =>
    r.fulfill({
      json: [found("bbbbbbbbbbb", "Laukiantis įrašas", ["Algirdas Sysas"]), found("ccccccccccc", "Be Seimo nario", [])],
    }),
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
  await expect(page.getByRole("link", { name: "Pokalbis apie biudžetą" })).toHaveAttribute(
    "href",
    `?p=review&video=${ID}`,
  );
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
      now.job.voices[0].match = {
        named: "Algirdas Sysas",
        host: null,
        closest: [["Algirdas Sysas", 0.71]],
      };
    } else {
      now.state = "loaded";
      now.job.passages = 21;
      now.job.listen_again = false;
    }
    return r.fulfill({ json: now });
  });
  await page.goto(`/?p=review&video=${ID}`);
  const load = page.getByRole("button", { name: "Add to the knowledge base" });
  await expect(page.locator("audio").first()).toHaveAttribute(
    "src",
    `/api/admin/interviews/${ID}/clip?start=12.5&end=30`,
  );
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
  // Nothing else waits, so the list is next.
  await expect(page).toHaveURL(/\?p=review$/);
  expect(answers[1]).toEqual({
    voices: { "0": 0, "1": null, "2": null },
    allow_unlimited: false,
  });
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
  await expect
    .poll(() => posted)
    .toEqual([
      {
        voices: { "0": null, "1": null, "2": null },
        accepted: { "0": "Algirdas Sysas" },
        allow_unlimited: false,
      },
    ]);
});

test("one sourced line stays while a video is processed", async ({ page }) => {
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
  await expect(page.locator(".loading-lines a")).toHaveAttribute(
    "href",
    /^https:\/\/(e-seimas\.lrs\.lt|lt\.wikisource\.org)\//,
  );
  await page.clock.runFor(21000);
  await expect(line).toHaveText(first);
});

test("every parliamentary group has the same number of loading lines", () => {
  const groups: Record<string, number> = {};
  for (const line of lines) if (line.fraction) groups[line.fraction] = (groups[line.fraction] ?? 0) + 1;
  expect(Object.keys(groups)).toHaveLength(7);
  expect(new Set(Object.values(groups)).size).toBe(1);
  expect(new Set(lines.map((l) => l.text)).size).toBe(lines.length);
});

// ------------------------------------------------------------------ in bulk

const passage = (name: string, mp_id: number, start: number) => ({
  name,
  mp_id,
  score: 0.81,
  start,
  end: start + 40,
  text: `${name} kalba`,
  url: `https://www.youtube.com/watch?v=${ID}&t=${start}s`,
});
const bulk = () => ({
  available: true,
  waiting: 500,
  most: 100,
  ready: 48,
  stopped_by: [] as string[],
  batch: null as object | null,
  named: [
    {
      video_id: ID,
      title: "Pokalbis apie biudžetą",
      channel: "OpTV",
      published: "2026-09-15",
      loaded_at: "2026-12-20",
      checked: false,
      needs_check: true,
      passages: [passage("Aidas Gedvilas", 47855, 54), passage("Algirdas Sysas", 7252, 300)],
    },
    {
      video_id: "aaaaaaaaaaa",
      title: "Kitas pokalbis",
      channel: "Delfi",
      published: "2026-08-01",
      loaded_at: "2026-12-19",
      checked: false,
      needs_check: true,
      passages: [passage("Algirdas Sysas", 7252, 12)],
    },
  ],
});

async function bulkPage(page: Page, now: ReturnType<typeof bulk>) {
  const sent: string[] = [];
  await page.route("https://www.youtube-nocookie.com/**", (r) =>
    r.fulfill({ contentType: "text/html", body: "<p>player</p>" }),
  );
  await page.route("**/api/me", (r) => r.fulfill({ json: ACCOUNT }));
  await page.route("**/api/admin/interviews/**", (r) => {
    const request = r.request();
    const path = new URL(request.url()).pathname.split("/interviews/")[1];
    if (["publish", "server", "activity"].includes(path)) return r.fulfill({ status: 404, json: { detail: "none" } });
    if (request.method() === "GET") return r.fulfill({ json: now });
    sent.push(`${request.method()} ${path} ${request.postData() ?? ""}`.trim());
    const id = path.split("/")[0];
    if (path === "bulk" && request.method() === "POST")
      now.batch = {
        state: "running",
        count: 30,
        reason: null,
        stopping: false,
        started_at: "2026-12-20",
        finished_at: null,
        videos: [
          {
            video_id: ID,
            title: "Pokalbis apie biudžetą",
            state: "loaded",
            by_voice: true,
            stage: "",
            progress: null,
            error: null,
          },
          {
            video_id: "ddddddddddd",
            title: "Dabar ruošiamas",
            state: "transcribing",
            by_voice: false,
            stage: "",
            progress: { done: 1, total: 4, unit: "frames" },
            error: null,
          },
        ],
      };
    if (path.endsWith("auto-right")) Object.assign(now.named.find((v) => v.video_id === id)!, { checked: true, needs_check: false });
    if (path.endsWith("auto-wrong")) {
      now.named = now.named.filter((v) => v.video_id !== id);
      now.stopped_by = [id];
    }
    return r.fulfill({ status: 204 });
  });
  await page.goto("/?p=bulk");
  return sent;
}

test("names given by voice are checked in an embedded player, one after another", async ({ page }) => {
  const sent = await bulkPage(page, bulk());
  const player = page.locator("iframe");
  await expect(player).toHaveAttribute(
    "src",
    `https://www.youtube-nocookie.com/embed/${ID}?start=54&end=94&autoplay=0&rel=0`,
  );
  await expect(player).toHaveAttribute("referrerpolicy", "strict-origin-when-cross-origin");
  await page.getByRole("group", { name: "Who to listen to" }).getByRole("button", { name: "Algirdas Sysas" }).click();
  await expect(player).toHaveAttribute("src", /start=300&end=340&autoplay=1/);
  await page.getByRole("button", { name: "Yes, all names are right" }).click();
  await expect(page.getByRole("heading", { name: "Check by ear: 1 left" })).toBeVisible();
  await expect(player).toHaveAttribute("src", /aaaaaaaaaaa\?start=12/);
  await page.getByRole("button", { name: "No, someone else" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Yes, a name is wrong" }).click();
  await expect(page.getByRole("alert")).toContainText("Automatic naming is off");
  await expect(page.getByRole("button", { name: "Start" })).toBeDisabled();
  expect(sent).toEqual([`POST ${ID}/auto-right {}`, "POST aaaaaaaaaaa/auto-wrong {}"]);
});

test("a bulk run is started, followed and stopped", async ({ page }) => {
  const sent = await bulkPage(page, bulk());
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByText("1 of 30")).toBeVisible();
  await expect(page.getByText("Dabar ruošiamas")).toBeVisible();
  await expect(page.getByText("25%")).toBeVisible();
  await page.getByRole("button", { name: "Stop after this video" }).click();
  await expect.poll(() => sent).toEqual(['POST bulk {"count":30}', "DELETE bulk {}"]);
});

for (const width of [375, 1280])
  test(`the bulk page fits a ${width} px screen`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await bulkPage(page, bulk());
    await expect(page.locator("iframe")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });

test("the list shows how far the running video is, apart from the queue", async ({ page }) => {
  await operator(page);
  const job = {
    ...OVERVIEW.jobs[0],
    names_saved: false,
    stage: "",
    progress: null as object | null,
  };
  await page.route("**/api/admin/interviews", (r) =>
    r.fulfill({
      json: {
        ...OVERVIEW,
        jobs: [
          {
            ...job,
            video_id: "ddddddddddd",
            title: "Laukia eilėje",
            state: "queued",
            stage: "waiting for another interview to finish",
          },
          {
            ...job,
            state: "transcribing",
            progress: { done: 45, total: 100, unit: "frames" },
          },
        ],
      },
    }),
  );
  await page.goto("/?p=review");
  await expect(page.getByText("Step 2 of 3: Writing down the speech · 45%")).toBeVisible();
  await expect(page.getByRole("progressbar")).toHaveAttribute("value", "0.45");
  await expect(page.getByRole("heading", { name: "In the queue: 1" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Laukia eilėje" })).toBeVisible();
});

for (const width of [375, 1280])
  test(`a clip plays in the video beside the voices at ${width} px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 });
    await operator(page);
    await page.route("https://www.youtube-nocookie.com/**", (r) => r.fulfill({ contentType: "text/html", body: "" }));
    const now = video();
    now.job.voices[1].samples = [{ start: 300.2, end: 340, text: "Kitas balsas" }];
    await page.route(`**/api/admin/interviews/${ID}`, (r) => r.fulfill({ json: now }));
    await page.goto(`/?p=review&video=${ID}`);
    const player = page.locator("iframe");
    await expect(player).toHaveAttribute("src", /start=12&end=30&autoplay=0/);
    const button = page.getByRole("button", {
      name: "Play voice B at 5:00 in the video",
    });
    await button.click();
    await expect(player).toHaveAttribute("src", new RegExp(`embed/${ID}\\?start=300&end=340&autoplay=1`));
    await expect(button).toHaveAttribute("aria-pressed", "true");
    await expect(player).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await info.attach("page", {
      body: await page.screenshot({ path: info.outputPath("page.png") }),
      contentType: "image/png",
    });
  });

test("a video still in the queue can be watched", async ({ page }) => {
  await operator(page);
  await page.route("https://www.youtube-nocookie.com/**", (r) => r.fulfill({ contentType: "text/html", body: "" }));
  await page.route(`**/api/admin/interviews/${ID}`, (r) => r.fulfill({ json: { ...video(), state: "queued" } }));
  await page.goto(`/?p=review&video=${ID}`);
  await expect(page.locator("iframe")).toHaveAttribute("src", /start=0&autoplay=0/);
});

test("approving a video opens the next one waiting", async ({ page }) => {
  await operator(page);
  await page.route("https://www.youtube-nocookie.com/**", (r) => r.fulfill({ contentType: "text/html", body: "" }));
  const NEXT = "eeeeeeeeeee";
  const now = video();
  now.job.voices = [voice("0", "A")];
  const jobs = () => [
    {
      ...OVERVIEW.jobs[0],
      video_id: "fffffffffff",
      title: "Ankstesnis",
      names_saved: false,
      stage: "",
      progress: null,
    },
    {
      ...OVERVIEW.jobs[0],
      state: now.state,
      names_saved: false,
      stage: "",
      progress: null,
    },
    {
      ...OVERVIEW.jobs[0],
      video_id: NEXT,
      title: "Kitas laukia",
      names_saved: false,
      stage: "",
      progress: null,
    },
  ];
  await page.route("**/api/admin/interviews", (r) => r.fulfill({ json: { ...OVERVIEW, jobs: jobs() } }));
  await page.route(`**/api/admin/interviews/${ID}`, (r) => r.fulfill({ json: now }));
  await page.route(`**/api/admin/interviews/${NEXT}`, (r) =>
    r.fulfill({ json: { ...video(), video_id: NEXT, title: "Kitas laukia" } }),
  );
  await page.route(`**/api/admin/interviews/${ID}/voices`, (r) => {
    now.state = "loading";
    return r.fulfill({ json: now });
  });
  await page.goto(`/?p=review&video=${ID}`);
  await page.getByLabel("Whose voice is A?").selectOption("Aidas Gedvilas (MP)");
  await page.getByLabel("I listened").check();
  await page.getByRole("button", { name: "Add to the knowledge base" }).click();
  await expect(page).toHaveURL(new RegExp(`video=${NEXT}$`));
  await expect(page.getByRole("heading", { name: "Kitas laukia" })).toBeVisible();
});

for (const width of [375, 1280])
  test(`the header publishes to the website at ${width} px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 800 });
    await operator(page);
    const now = {
      state: "never",
      target: "user@example.lt:app",
      problem: null,
      started_at: null,
      finished_at: null,
      published_at: null as string | null,
      lines: [] as string[],
      new: 3,
      unchecked: 2,
    };
    let sent = 0;
    await page.route("**/api/admin/interviews/publish", (r) => {
      if (r.request().method() === "POST") {
        sent += 1;
        now.state = "running";
        now.lines = ["120 MB 45%"];
        return r.fulfill({ status: 202, json: {} });
      }
      return r.fulfill({ json: now });
    });
    await page.goto("/?p=review");
    await page.getByRole("button", { name: "Publish (3 new)" }).click();
    const dialog = page.getByRole("dialog", { name: "Publish to the website" });
    await expect(dialog).toContainText("2 interviews were named by voice and not checked by ear");
    expect(sent).toBe(0);
    await info.attach("page", {
      body: await page.screenshot({ path: info.outputPath("page.png") }),
      contentType: "image/png",
    });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await dialog.getByRole("button", { name: "Publish to example.lt" }).click();
    await expect(dialog).toContainText("120 MB 45%");
    Object.assign(now, {
      state: "done",
      published_at: "2026-12-20T15:00:00+00:00",
      new: 0,
      lines: ["Published."],
    });
    await expect(dialog).toContainText("The website has the new data");
    expect(sent).toBe(1);
  });

for (const width of [1280, 390])
  test(`the header restarts the local server at ${width} px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 800 });
    await operator(page);
    let started = "one";
    let down = false;
    let refuse = true;
    await page.route("**/api/admin/interviews/publish", (r) =>
      r.fulfill({
        json: {
          state: "never",
          target: null,
          problem: null,
          started_at: null,
          finished_at: null,
          published_at: null,
          lines: [],
          new: 3,
          unchecked: 0,
        },
      }),
    );
    await page.route("**/api/admin/interviews/server", (r) => (down ? r.abort() : r.fulfill({ json: { started } })));
    await page.route("**/api/admin/interviews/server/restart", (r) => {
      if (refuse)
        return r.fulfill({
          status: 422,
          json: {
            detail: "not restarted, the code does not load: SyntaxError",
          },
        });
      down = true;
      return r.fulfill({ status: 202, json: { started } });
    });
    await page.goto("/?p=review");
    await page.getByRole("button", { name: "Restart server" }).click();
    const dialog = page.getByRole("dialog", { name: "Restart server" });
    await expect(dialog).toContainText("the code does not load");
    await dialog.getByRole("button", { name: "Close" }).click();

    refuse = false;
    await page.getByRole("button", { name: "Restart server" }).click();
    await expect(page.getByRole("button", { name: "Restarting…" })).toBeDisabled();
    await info.attach("page", {
      body: await page.screenshot({ path: info.outputPath("page.png") }),
      contentType: "image/png",
    });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    started = "two";
    down = false;
    await expect(page.getByRole("button", { name: "Server restarted" })).toBeEnabled();
  });

test("long lists come in pages of 25, and a filter goes back to the first", async ({ page }) => {
  await operator(page);
  const many = Array.from({ length: 60 }, (_, i) =>
    found(`v${String(i).padStart(10, "0")}`, `Įrašas ${i + 1}`, ["Algirdas Sysas"]),
  );
  await page.route("**/api/admin/interviews/videos", (r) => r.fulfill({ json: many }));
  const loaded = Array.from({ length: 30 }, (_, i) => ({
    ...OVERVIEW.jobs[0],
    video_id: `k${String(i).padStart(10, "0")}`,
    title: `Pridėtas ${i + 1}`,
    state: "loaded",
  }));
  await page.route("**/api/admin/interviews", (r) =>
    r.fulfill({ json: { ...OVERVIEW, jobs: [...OVERVIEW.jobs, ...loaded] } }),
  );
  await page.goto("/?p=review");

  const videos = page.getByRole("navigation", { name: "Videos found on YouTube: pages" });
  await expect(videos).toContainText("1–25 of 60");
  await expect(page.getByRole("link", { name: "Įrašas 26" })).toHaveCount(0);
  await videos.getByRole("button", { name: "Next" }).click();
  await expect(videos).toContainText("26–50 of 60");
  await expect(page.getByRole("link", { name: "Įrašas 26" })).toBeVisible();
  await page.getByLabel("Title contains").fill("Įrašas 5");
  await expect(page.getByRole("link", { name: "Įrašas 5", exact: true })).toBeVisible();
  await expect(videos).toHaveCount(0); // one page: no pager

  const kb = page.getByRole("navigation", { name: "In the knowledge base: pages" });
  await expect(kb).toContainText("1–25 of 30");
  await kb.getByRole("button", { name: "Next" }).click();
  await expect(kb).toContainText("26–30 of 30");
  await expect(page.getByRole("link", { name: "Pridėtas 30" })).toBeVisible();
  await expect(kb.getByRole("button", { name: "Next" })).toBeDisabled();
});

for (const width of [1280, 390])
  test(`the bar at the bottom shows what runs and the memory it takes at ${width} px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 800 });
    await operator(page);
    const GB = 2 ** 30;
    let running = true;
    let skipped = false;
    const sent: string[] = [];
    await page.route(/\/api\/admin\/interviews\/(bulk|[\w-]{11}\/stop)/, (r) => {
      const url = new URL(r.request().url());
      sent.push(`${r.request().method()} ${url.pathname.split("/interviews/")[1]}${url.search}`);
      if (url.pathname.endsWith("/stop")) skipped = true;
      else running = r.request().method() === "POST";
      return r.fulfill({ status: 204 });
    });
    await page.route("**/api/admin/interviews/activity", (r) =>
      r.fulfill({
        json: {
          total: 16 * GB,
          available: 2 * GB,
          swap: 26 * GB,
          cpu: 40,
          bulk: { running, stopping: false, done: 12, count: 30 },
          jobs: [
            { name: "This server", video_id: null, pid: 1, memory: 2 * GB, cpu: 1, seconds: 20000, helpers: [] },
            {
              name: "Bulk naming run, now: Pokalbis apie biudžetą",
              video_id: ID,
              pid: 2,
              memory: 11.7 * GB,
              cpu: 38,
              seconds: 2800,
              helpers: ["ffmpeg"],
              title: "Pokalbis apie biudžetą",
              doing: "Writing down the speech",
              waiting: false,
              percent: 89,
              step_seconds: 2520,
              warning: skipped ? null : "slow: 42 min on a 15 min video",
              can_stop: true,
            },
            {
              name: "Preparing: Kitas",
              video_id: "ddddddddddd",
              pid: 3,
              memory: 0,
              cpu: 0,
              seconds: 60,
              helpers: [],
              title: "Kitas",
              doing: "Waiting",
              waiting: true,
              percent: null,
              step_seconds: 0,
              warning: null,
              can_stop: true,
            },
          ],
          containers: [{ name: "Docker: files-db-1", memory: 0.3 * GB, cpu: 0 }],
          others: [{ name: "Google Chrome", memory: 9.3 * GB }],
        },
      }),
    );
    await page.goto("/?p=review");
    const bar = page.getByRole("complementary", { name: "Activity on this computer" });
    await expect(bar).toContainText("Memory 14.0 GB of 16.0 GB · on disk 26.0 GB");
    await expect(bar.getByRole("status")).toContainText("slow: 42 min on a 15 min video");
    await expect(bar).toContainText("Writing down the speech 89% · 42 min");
    await expect(bar).toContainText("1 more video waits for its turn");
    await expect(bar).toContainText("Bulk run: 12 of 30");
    await info.attach("bar", {
      body: await page.screenshot({ path: info.outputPath("bar.png") }),
      contentType: "image/png",
    });
    const dialog = page.getByRole("dialog");
    await bar.getByRole("button", { name: "Skip", exact: true }).click();
    await dialog.getByRole("button", { name: "Skip this video" }).click();
    await expect(bar.getByRole("status")).toHaveCount(0);
    await bar.getByRole("button", { name: "Stop bulk run" }).click();
    await dialog.getByRole("button", { name: "Stop the run" }).click();
    await bar.getByRole("button", { name: "Start bulk run (30)" }).click();
    await expect(bar.getByRole("button", { name: "Stop bulk run" })).toBeVisible();
    expect(sent).toEqual([`POST ${ID}/stop`, "DELETE bulk?now=true", "POST bulk"]);
    await bar.getByRole("button", { name: "Details" }).click();
    await expect(bar.getByRole("link", { name: "Bulk naming run, now: Pokalbis apie biudžetą" })).toHaveAttribute(
      "href",
      `?p=review&video=${ID}`,
    );
    await expect(bar).toContainText("Docker: files-db-1");
    await expect(bar).toContainText("Google Chrome");
    await info.attach("page", {
      body: await page.screenshot({ path: info.outputPath("page.png") }),
      contentType: "image/png",
    });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });

test("a deleted video says it is skipped, and that can be undone", async ({ page }) => {
  await operator(page);
  const now = { ...video(), state: "skipped", job: null as unknown };
  await page.route(`**/api/admin/interviews/${ID}`, (r) => r.fulfill({ json: now }));
  await page.route(`**/api/admin/interviews/${ID}/skipped`, (r) => {
    expect(r.request().method()).toBe("DELETE");
    now.state = "todo";
    return r.fulfill({ status: 204 });
  });
  await page.goto(`/?p=review&video=${ID}`);
  await expect(page.getByText("does not download it again")).toBeVisible();
  await page.getByRole("button", { name: "Stop skipping it" }).click();
  await expect(page.getByRole("heading", { name: "Who speaks?" })).toBeVisible();
});

test("a video is deleted only after the page's own question is answered", async ({ page }) => {
  await operator(page);
  const sent: string[] = [];
  await page.route(`**/api/admin/interviews/${ID}`, (r) => {
    if (r.request().method() === "GET") return r.fulfill({ json: video() });
    sent.push(r.request().method());
    return r.fulfill({ status: 204 });
  });
  await page.goto(`/?p=review&video=${ID}`);
  const ask = page.getByRole("button", { name: "Delete this work" });
  const dialog = page.getByRole("dialog", { name: "Delete this work?" });
  await ask.click();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await ask.click();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  expect(sent).toEqual([]);
  await ask.click();
  await dialog.getByRole("button", { name: "Delete" }).click();
  await expect(page).toHaveURL(/\?p=review$/);
  expect(sent).toEqual(["DELETE"]);
});

test("beside a suggestion, the other voices start as unknown and a person left without a voice is listed", async ({
  page,
}) => {
  await operator(page);
  const path = `**/api/admin/interviews/${ID}`;
  let offers: Record<string, string> = { "1": "Rūta Janutienė" };
  await page.route(path, (r) => r.fulfill({ json: video() }));
  await page.route(path + "/suggestions", (r) => r.fulfill({ json: offers }));
  await page.goto(`/?p=review&video=${ID}`);
  const mp = page.getByLabel("Whose voice is A?");
  await expect(mp).toHaveValue("nobody");
  await expect(page.getByText("No voice is named as: Aidas Gedvilas.")).toBeVisible();
  const load = page.getByRole("button", { name: "Add to the knowledge base" });
  await expect(load).toBeDisabled(); // still only after listening
  await page.getByLabel("I listened").check();
  await expect(load).toBeEnabled();
  await mp.selectOption({ label: "Aidas Gedvilas (MP)" });
  await expect(page.getByText("No voice is named as")).toHaveCount(0);

  offers = {}; // nobody recognised: every voice is asked about
  await page.reload();
  await expect(page.getByText("Still to answer: A, B")).toBeVisible();
});
