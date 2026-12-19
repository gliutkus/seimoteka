import { expect, type Page, test } from "@playwright/test";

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
const passage = (start: number, speaker: string | null, mp_id: number | null, text: string) => ({
  start,
  speaker,
  mp_id,
  text,
  url: `https://www.youtube.com/watch?v=${ID}&t=${start}s`,
});

test("anyone finds an interview by its speaker and reads who said what", async ({ page }) => {
  await page.route("**/api/me", (r) => r.fulfill({ status: 503 }));
  await page.route("**/api/interviews", (r) => r.fulfill({ json: LIST }));
  await page.route(`**/api/interviews/${ID}`, (r) =>
    r.fulfill({
      json: {
        ...LIST[0],
        url: `https://www.youtube.com/watch?v=${ID}`,
        reviewed_at: null,
        passages: [
          passage(15, "Rūta Janutienė", null, "Kaip vertinate biudžetą?"),
          passage(3725, "Aidas Gedvilas", 47855, "Manau, kad jis per didelis."),
          passage(3800, null, null, "Nežinomo žmogaus žodžiai."),
        ],
      },
    }),
  );
  await page.goto("/?p=interviu");
  await page.getByLabel("Kalbantysis").selectOption("Aidas Gedvilas");
  await expect(page.getByText("Kitas pokalbis")).toHaveCount(0);
  await page.getByRole("link", { name: "Pokalbis apie biudžetą" }).click();
  await expect(page.getByRole("heading", { name: "Kalbėtojas nenustatytas" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Klausytis nuo 1:02:05" })).toHaveAttribute("href", /t=3725s$/);
  await page.getByRole("combobox", { name: /Rodyti/ }).selectOption("Aidas Gedvilas");
  await expect(page.getByText("Kaip vertinate biudžetą?")).toHaveCount(0);
  await expect(page.getByText("Manau, kad jis per didelis.")).toBeVisible();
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
