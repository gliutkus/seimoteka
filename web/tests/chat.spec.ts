import { expect, type Page, test } from "@playwright/test";

const CONVERSATION = "11111111-1111-4111-8111-111111111111";
const TURN = "22222222-2222-4222-8222-222222222222";
const VOTE = "https://www.lrs.lt/sip/portal.show?p_r=35727&p_k=1&p_a=sale_bals&p_bals_id=-58679";
const QUESTION = "Kaip balsavo Petras Dargis?";
const ANSWER = `Petras Dargis balsavo „už“. Rezultatas: pritarta [balsavimo puslapis](${VOTE}).`;
const USAGE = { model_calls: 3, input_tokens: 6281, output_tokens: 212, cost_usd: 0.0024 };

const META = {
  model: "openai/gpt-6-luna",
  max_question: 1000,
  last_vote: "2026-09-22",
  votes: 3724,
  passages: 74574,
  retention_days: 90,
};

function sse(events: object[]): string {
  return events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join(": ping\n\n");
}

const STREAM = [
  { type: "turn", id: TURN },
  { type: "plan", route: "votes", parts: [QUESTION] },
  { type: "tool_call", name: "voting_record", args: { mp: "Petras Dargis" } },
  { type: "tool_result", name: "voting_record", content: "{}", artifact: { votes: [] } },
  { type: "preview", text: "Petras Dargis balsavo „už“. " },
  { type: "answer", text: ANSWER, usage: USAGE },
  { type: "sources", items: [{ url: VOTE, label: "Balsavimas 2026-04-23: projektas" }] },
];

async function mockApi(page: Page, stream: object[] | string = STREAM) {
  await page.route("**/api/meta", (route) => route.fulfill({ json: META }));
  await page.route("**/api/conversations", (route) =>
    route.fulfill({ status: 201, json: { id: CONVERSATION, created_at: "2026-11-21T10:00:00Z", turns: [] } }),
  );
  await page.route(`**/api/conversations/${CONVERSATION}/turns`, (route) =>
    route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream" },
      body: typeof stream === "string" ? stream : sse(stream),
    }),
  );
}

async function ask(page: Page, question = QUESTION) {
  await page.getByLabel("Jūsų klausimas").fill(question);
  await page.getByRole("button", { name: "Klausti" }).click();
}

test("a question is answered with its sources, and the link opens safely", async ({ page }) => {
  await mockApi(page);
  await page.goto("/");
  await expect(page.getByText(/Klauskite, kaip balsavo/)).toBeVisible();
  await ask(page);

  const turn = page.getByTestId("turn");
  await expect(turn.getByText(QUESTION)).toBeVisible();
  const link = turn.getByRole("link", { name: "balsavimo puslapis" });
  await expect(link).toHaveAttribute("href", VOTE);
  await expect(link).toHaveAttribute("target", "_blank");
  await expect(link).toHaveAttribute("rel", "noopener noreferrer");
  await expect(turn.getByText("Užklausų modeliui: 3")).toBeVisible();

  await turn.getByText("Šaltiniai (1)").click();
  await expect(turn.getByRole("link", { name: "Balsavimas 2026-04-23: projektas" })).toBeVisible();
  await turn.getByText("Kaip ieškota").click();
  await expect(turn.getByText("Seimo nario balsavimai")).toBeVisible();

  await expect(page).toHaveURL(new RegExp(`\\?c=${CONVERSATION}$`));
  await expect(page.getByLabel("Jūsų klausimas")).toHaveValue("");
});

test("an answer whose statements could not be checked says so beside it", async ({ page }) => {
  const support = { type: "support", statements: 1, unsupported: 0 };
  const withCheck = (status: string) => [...STREAM.slice(0, 4), { ...support, status }, ...STREAM.slice(5)];
  await mockApi(page, withCheck("unchecked"));
  await page.goto("/");
  await ask(page);
  const turn = page.getByTestId("turn");
  await expect(turn.getByRole("status").filter({ hasText: "Nepavyko patikrinti" })).toBeVisible();
  await expect(turn.getByRole("link", { name: "balsavimo puslapis" })).toBeVisible();

  // A check that found nothing wrong is told only among the search details.
  await mockApi(page, withCheck("supported"));
  await page.goto("/");
  await ask(page);
  await expect(turn.getByRole("status").filter({ hasText: "Kitas kalbos modelis" })).toHaveCount(0);
  await turn.getByText("Kaip ieškota").click();
  await expect(turn.getByText("Tai modelio vertinimas, ne įrodymas.")).toBeVisible();
});

test("a reload shows the conversation from the server", async ({ page }) => {
  await mockApi(page);
  await page.route(`**/api/conversations/${CONVERSATION}`, (route) =>
    route.fulfill({
      json: {
        id: CONVERSATION,
        created_at: "2026-11-21T10:00:00Z",
        turns: [
          {
            id: TURN,
            asked_at: "2026-11-21T10:00:01Z",
            question: QUESTION,
            answer: ANSWER,
            error: null,
            events: STREAM.slice(1, 4),
            usage: USAGE,
            sources: STREAM[6].items,
          },
        ],
      },
    }),
  );
  await page.goto(`/?c=${CONVERSATION}`);
  await expect(page.getByRole("link", { name: "balsavimo puslapis" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Atsisiųsti (Markdown)" })).toHaveAttribute(
    "href",
    `/api/conversations/${CONVERSATION}/export?format=md`,
  );
});

test("a failed turn shows the server's message and no answer", async ({ page }) => {
  await mockApi(page, [
    { type: "turn", id: TURN },
    { type: "preview", text: "Pusė atsakymo. " },
    { type: "error", message: "Nepavyko atsakyti. Bandykite dar kartą." },
  ]);
  await page.goto("/");
  await ask(page);
  await expect(page.getByRole("alert")).toHaveText("Nepavyko atsakyti. Bandykite dar kartą.");
  await expect(page.getByText("Pusė atsakymo.")).toHaveCount(0);
});

test("a stream cut off before the end says so", async ({ page }) => {
  await mockApi(page, sse(STREAM.slice(0, 5)));
  await page.goto("/");
  await ask(page);
  await expect(page.getByRole("alert")).toHaveText(/Ryšys nutrūko/);
  await expect(page.getByRole("button", { name: "Klausti" })).toBeDisabled(); // empty box
});

test("a withheld answer says why", async ({ page }) => {
  await mockApi(page, [
    { type: "turn", id: TURN },
    { type: "ungrounded", errors: [] },
    { type: "answer", text: "Nepavyko gauti duomenų iš Seimo įrašo.", usage: USAGE },
    { type: "sources", items: [] },
  ]);
  await page.goto("/");
  await ask(page);
  await expect(page.getByRole("status")).toHaveText(/Nė vienas įrankis negrąžino duomenų/);
  await expect(page.getByText("Nepavyko gauti duomenų iš Seimo įrašo.")).toBeVisible();
});

const RECORD = {
  type: "tool_result",
  name: "voting_record",
  content: "{}",
  artifact: {
    mp: "Petras Dargis",
    votes: [
      {
        voted_at: "2026-04-23T12:41:00+03:00",
        subject: "Pridėtinės vertės mokesčio įstatymo projektas",
        stage: "Priėmimas",
        kind: "normal",
        formulation: "Už įstatymo priėmimą",
        choice: "uz",
        fraction_then: "LSDPF",
        result: "pritarta",
        source: VOTE,
      },
    ],
  },
};
const PROGRAMME = "https://www.vrk.lt/documents/10180/79780";
const SEARCH = {
  type: "tool_result",
  name: "search_documents",
  content: "{}",
  artifact: {
    queries: ["pensijų kaupimo", "pensijų fondai"],
    passages: [
      {
        doc_type: "programme",
        title: "Lietuvos socialdemokratų partija — 2024 m. programa",
        doc_date: "2024-09-06",
        speaker_name: null,
        section: "Socialinė apsauga",
        source_url: PROGRAMME,
        content: "Peržiūrėsime antrosios pakopos pensijų kaupimą.",
        found_by: [0, 1],
        lexical_rank: 1,
        dense_rank: 3,
        score: 0.06557,
      },
      {
        doc_type: "stenogram",
        title: "Posėdis",
        doc_date: "2026-03-10",
        speaker_name: "Kažkas",
        section: null,
        source_url: "javascript:alert(1)",
        content: "Tekstas.",
        found_by: [1],
        lexical_rank: null,
        dense_rank: 2,
        score: 0.01639,
      },
    ],
  },
};

test("tool results are shown as tables with links, and passages with their ranks", async ({ page }) => {
  await mockApi(page, [...STREAM.slice(0, 3), RECORD, SEARCH, ...STREAM.slice(4)]);
  await page.goto("/");
  await ask(page);
  const turn = page.getByTestId("turn");
  await turn.getByText("Kaip ieškota").click();

  const votes = turn.getByRole("table", { name: "Balsavimai" });
  await expect(votes.getByRole("cell", { name: "2026-04-23 12:41" })).toBeVisible();
  await expect(votes.getByRole("cell", { name: "už", exact: true })).toBeVisible();
  await expect(votes.getByRole("link", { name: "balsavimas" })).toHaveAttribute("href", VOTE);

  const passages = turn.getByRole("table", { name: "Rastos ištraukos" });
  const first = passages.getByRole("row").nth(1);
  await expect(first.getByRole("cell", { name: "Rinkimų programa" })).toBeVisible();
  await expect(first.getByRole("cell", { name: "užklausa, 1 formuluotė" })).toBeVisible();
  await expect(first.getByRole("cell", { name: "0.0656" })).toBeVisible();
  await expect(first.getByRole("link", { name: "atverti" })).toHaveAttribute("href", PROGRAMME);
  for (const width of [1280, 375]) {
    await page.setViewportSize({ width, height: 812 });
    const layout = await passages.evaluate(table => {
      const cells = table.querySelectorAll("th, td:nth-child(3), td:nth-child(4), td:nth-child(n+6)");
      const split = Array.from(cells).filter(cell => {
        const range = document.createRange();
        range.selectNodeContents(cell);
        return new Set(Array.from(range.getClientRects(), rect => Math.round(rect.top))).size > 1;
      });
      return { split: split.map(cell => cell.textContent), overflow: document.documentElement.scrollWidth > innerWidth };
    });
    expect(layout).toEqual({ split: [], overflow: false });
  }
  // A source that is not a web link is not made a link.
  await expect(passages.getByRole("link")).toHaveCount(1);
  await expect(turn.getByText("pensijų fondai")).toBeVisible();

  await turn.getByText(/Socialinė apsauga/).click();
  await expect(turn.getByText("Peržiūrėsime antrosios pakopos pensijų kaupimą.")).toBeVisible();
});

test("an answer has its own page, without the rest of its conversation", async ({ page }) => {
  await mockApi(page);
  await page.goto("/");
  await ask(page);
  const link = page.getByRole("link", { name: "Nuoroda į šį atsakymą" });
  await expect(link).toHaveAttribute("href", `?t=${TURN}`);

  await page.route(`**/api/turns/${TURN}`, (route) =>
    route.fulfill({
      json: {
        id: TURN,
        asked_at: "2026-11-21T10:00:01Z",
        question: QUESTION,
        answer: ANSWER,
        error: null,
        events: STREAM.slice(1, 4),
        usage: USAGE,
        sources: STREAM[6].items,
      },
    }),
  );
  await link.click();
  await expect(page).toHaveURL(new RegExp(`\\?t=${TURN}$`));
  await expect(page.getByText(/Vienas atsakymas iš pokalbio/)).toBeVisible();
  await expect(page.getByRole("link", { name: "balsavimo puslapis" })).toHaveAttribute("href", VOTE);
  await expect(page.getByLabel("Jūsų klausimas")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Nuoroda į šį atsakymą" })).toHaveCount(0);
});

test("an unknown answer link says so", async ({ page }) => {
  await page.route("**/api/turns/*", (route) => route.fulfill({ status: 404, json: { detail: "No such answer." } }));
  await page.goto(`/?t=${TURN}`);
  await expect(page.getByRole("alert")).toHaveText("Tokio atsakymo nėra.");
});

test("tool arguments and errors are shown as written, never as markup", async ({ page }) => {
  // They are not checked as the answer is: Markdown or HTML in them must not
  // become an image, which loads by itself, or a link.
  const image = "![p](https://attacker.example/p.png)";
  const html = '<img src="https://attacker.example/q.png">';
  await mockApi(page, [
    { type: "turn", id: TURN },
    { type: "tool_call", name: "voting_record", args: { mp: image } },
    { type: "tool_error", name: "voting_record", content: `No MP named ${html}` },
    { type: "ungrounded", errors: ["no MP"] },
    { type: "answer", text: "Įrašas to nerodo.", usage: USAGE },
    { type: "sources", items: [] },
  ]);
  const requests: string[] = [];
  page.on("request", (r) => requests.push(r.url()));
  await page.goto("/");
  await ask(page);
  const turn = page.getByTestId("turn");
  await turn.getByText("Kaip ieškota").click();
  await expect(turn.getByText(`mp=${image}`)).toBeVisible();
  await expect(turn.getByText(`No MP named ${html}`)).toBeVisible();
  await expect(turn.locator("img")).toHaveCount(0);
  await expect(turn.locator('a[href*="attacker"]')).toHaveCount(0);
  expect(requests.filter((url) => url.includes("attacker"))).toEqual([]);
});

test("a citation shows the vote it cites, on hover and from its button", async ({ page }) => {
  await mockApi(page, [...STREAM.slice(0, 3), RECORD, ...STREAM.slice(4)]);
  await page.goto("/");
  await ask(page);
  const turn = page.getByTestId("turn");
  const link = turn.getByRole("link", { name: "balsavimo puslapis" });
  await expect(link).toHaveAttribute("href", VOTE);

  await link.hover();
  const tip = page.getByRole("region", { name: "Rodyti, ką rodo šaltinis" });
  await expect(tip).toContainText("Pridėtinės vertės mokesčio įstatymo projektas");
  await expect(tip).toContainText("2026-04-23 12:41 · Priėmimas · pritarta · Petras Dargis: už");
  await page.mouse.move(0, 0);
  await expect(tip).toHaveCount(0);

  const button = turn.getByRole("button", { name: "Rodyti, ką rodo šaltinis" });
  await button.click();
  await expect(button).toHaveAttribute("aria-expanded", "true");
  await page.mouse.move(0, 0);
  await expect(tip).toBeVisible(); // opened by the button, it stays open
  await page.keyboard.press("Escape");
  await expect(tip).toHaveCount(0);
});

test("the start page asks an example question in Lithuanian", async ({ page }) => {
  await mockApi(page);
  let sent = "";
  await page.route(`**/api/conversations/${CONVERSATION}/turns`, (route) => {
    sent = JSON.parse(route.request().postData() ?? "{}").question;
    return route.fulfill({ status: 200, headers: { "content-type": "text/event-stream" }, body: sse(STREAM) });
  });
  await page.goto("/");
  await page.getByRole("button", { name: /pensijų kaupimo/ }).click();
  await expect(page.getByTestId("turn")).toBeVisible();
  expect(sent).toBe("Ką partijos 2024 m. rinkimų programose žadėjo dėl pensijų kaupimo?");
  await expect(page.getByRole("button", { name: /pensijų kaupimo/ })).toHaveCount(0);
});

test.describe("in English", () => {
  test.use({ locale: "en-GB" });

  test("the interface is in English, with each example's Lithuanian beside it", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    const example = page.getByRole("button", { name: /What did parties promise about pension savings/ });
    await expect(example).toContainText("Ką partijos 2024 m. rinkimų programose");
    await page.getByLabel("Your question").fill(QUESTION);
    await page.getByRole("button", { name: "Ask", exact: true }).click();
    const turn = page.getByTestId("turn");
    await expect(turn.getByText("Model calls: 3")).toBeVisible();
    await turn.getByText("How it searched").click();
    await expect(turn.getByText("An MP's votes")).toBeVisible();
  });

  test("the language can be switched, and the choice is kept", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await page.getByRole("button", { name: "Lietuviškai" }).click();
    await expect(page.getByLabel("Jūsų klausimas")).toBeVisible();
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("lang", "lt");
    await expect(page.getByRole("button", { name: "English" })).toBeVisible();
  });

  test("the page on how it works says what is stored", async ({ page }) => {
    await mockApi(page);
    await page.goto("/");
    await page.getByRole("link", { name: "How it works" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("How it works");
    await expect(page.getByText(/In the data: 3,724 votes/)).toBeVisible();
    await expect(page.getByRole("heading", { name: "What is stored" })).toBeVisible();
    await expect(page.getByText(/Anyone with the link can read it/)).toBeVisible();
    await expect(page.getByText(/deleted after 90 days/)).toBeVisible();
  });
});

test("a limit's refusal is said in the interface's words", async ({ page }) => {
  await mockApi(page);
  await page.route(`**/api/conversations/${CONVERSATION}/turns`, (route) =>
    route.fulfill({ status: 429, headers: { "retry-after": "600" }, json: { detail: "too_many_questions" } }),
  );
  await page.goto("/");
  await ask(page);
  await expect(page.getByTestId("turn").getByRole("alert")).toHaveText(
    "Per daug klausimų per valandą. Pabandykite vėliau.",
  );
});

const VOTE_VIEW = {
  id: -59987,
  voted_at: "2026-08-25 12:57",
  subject: "Švietimo įstatymo projektas (Nr. XVP-1405GR)",
  formulation: "dėl viso grąžinto įstatymo priėmimo be pakeitimų",
  kind: "standard",
  formulation_a: null,
  formulation_b: null,
  bill_number: "XVP-1405",
  stage: "Priėmimas",
  result: "nepritarta",
  total_for: 1,
  total_against: 2,
  total_abstain: 0,
  total_voted: 3,
  total_members: 141,
  source: VOTE,
  members: [
    { mp_id: 1, name: "Aidas Gedvilas", fraction: "DFVL", choice: "uz" },
    { mp_id: 2, name: "Martynas Gedvilas", fraction: "LSF", choice: "pries" },
    { mp_id: 3, name: "Rima Baškienė", fraction: "DFVL", choice: "pries" },
    { mp_id: 4, name: "Jonas Jonaitis", fraction: null, choice: "nebalsavo" },
  ],
  fractions: [
    { fraction: "DFVL", listed: 2, choices: { uz: 1, pries: 1 } },
    { fraction: "LSF", listed: 1, choices: { pries: 1 } },
    { fraction: null, listed: 1, choices: { nebalsavo: 1 } },
  ],
};
const METHOD = { lt: "Apibrėžimas.", en: "Definition." };
const CARD = {
  mp_id: 3,
  name: "Rima Baškienė",
  fraction: "DFVL",
  fraction_name: "Demokratų frakcija „Vardan Lietuvos“",
  nominated_by: "Demokratų sąjunga „Vardan Lietuvos“",
  elected_via: "list",
  constituency: null,
  constituency_no: null,
  terms_served: 4,
  date_from: "2024-11-14",
  date_to: null,
  source_url: "https://www.lrs.lt/sip/portal.show?p_asm_id=3",
  figures: { listed: 10, voted: 8, compared: 8, same: 6, with_fraction: 0.75, participation: 0.8, method: METHOD },
  votes: [
    {
      vote_id: -59987,
      voted_at: "2026-08-25 12:57",
      subject: "Švietimo įstatymo projektas",
      stage: "Priėmimas",
      result: "nepritarta",
      choice: "pries",
      fraction_then: "DFVL",
      source: VOTE,
    },
  ],
  speeches: [
    { date: "2026-06-23", title: "Posėdis", section: "Klausimas", excerpt: "Kalbu apie ligonines.", source: "https://e-seimas.lrs.lt/1" },
  ],
  interviews: [],
};

async function mockRecord(page: Page) {
  await page.route("**/api/votes/-59987", (route) => route.fulfill({ json: VOTE_VIEW }));
  await page.route("**/api/mps/3/card", (route) => route.fulfill({ json: CARD }));
  await page.route("**/api/mps/3", (route) =>
    route.fulfill({
      json: {
        ...CARD,
        positions: [{ body: "Biudžeto ir finansų komitetas", role: "Komiteto narė", date_from: "2024-11-19" }],
        fractions: [{ fraction: "DFVL", fraction_name: "Demokratų frakcija „Vardan Lietuvos“", compared: 8, same: 6, share: 0.75 }],
        fractions_method: METHOD,
        findings: [],
      },
    }),
  );
}

test("a vote from the open data portal says so, and a checked one does not", async ({ page }) => {
  await mockRecord(page);
  await page.goto("/?v=-59987");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(VOTE_VIEW.subject);
  await expect(page.getByRole("note")).toHaveCount(0);
  await page.route("**/api/votes/-59987", (route) => route.fulfill({ json: { ...VOTE_VIEW, record_source: "portal" } }));
  await page.reload();
  await expect(page.getByRole("note")).toContainText("data.gov.lt");
});

test("a vote's page draws every member and shows their card", async ({ page }) => {
  await mockRecord(page);
  await page.goto("/?v=-59987");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(VOTE_VIEW.subject);
  await expect(page.getByRole("link", { name: "Balsavimas Seimo svetainėje" })).toHaveAttribute("href", VOTE);
  await expect(page.locator("main svg circle[data-mp]")).toHaveCount(4);
  await expect(page.locator("main svg text")).toHaveText(["DFVL", "LSF", "be frakcijos"]);
  await expect(page.getByText(/ne pagal tikrąsias vietas salėje/)).toBeVisible();

  await page.locator('svg circle[data-mp="3"]').hover();
  const card = page.getByRole("dialog");
  await expect(card).toContainText("Rima Baškienė");
  await expect(card).toContainText("DFVL");
  await expect(card).toContainText("prieš");
  await expect(card.getByRole("link", { name: "Visas profilis" })).toHaveAttribute("href", "?mp=3");

  await page.getByRole("tab", { name: "Pagal Seimo narius" }).click();
  const table = page.getByRole("table", { name: "Pagal Seimo narius" });
  await expect(table.getByRole("row")).toHaveCount(5);
  await expect(table.getByRole("button", { name: "Rodyti Seimo nario kortelę: Rima Baškienė" })).toBeVisible();
  const memberLink = table.getByRole("link", { name: "Rima Baškienė" });
  // Finish scrolling before focus, since page scrolling dismisses floating cards.
  await memberLink.scrollIntoViewIfNeeded();
  await memberLink.focus();
  await expect(card).toContainText("75 %");
  await expect(card).toContainText("Kalbu apie ligonines.");
});

test("an MP's profile shows the figures with their definitions", async ({ page }) => {
  await mockRecord(page);
  await page.goto("/?mp=3");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Rima Baškienė");
  await expect(page.getByText("Balsavo kaip savo frakcija")).toBeVisible();
  await expect(page.getByText("6 iš 8").first()).toBeVisible();
  await expect(page.getByText("Apibrėžimas.").first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Švietimo įstatymo projektas" })).toHaveAttribute("href", "?v=-59987");
  await expect(page.getByText("Kalbos pirmininkaujant posėdžiui nerodomos.")).toBeVisible();
  await expect(page.getByText("Įraše jų nėra.")).toBeVisible(); // no findings, said so
});

test("a vote in an answer's table links to its page", async ({ page }) => {
  const record = { ...RECORD, artifact: { ...RECORD.artifact, votes: [{ ...RECORD.artifact.votes[0], vote_id: -59987 }] } };
  await mockApi(page, [...STREAM.slice(0, 3), record, ...STREAM.slice(4)]);
  await page.route("**/api/mps", (route) => route.fulfill({ json: [{ mp_id: 9, name: "Petras Dargis", fraction: "LSDPF" }] }));
  await page.goto("/");
  await ask(page);
  const turn = page.getByTestId("turn");
  await turn.getByText("Kaip ieškota").click();
  await expect(turn.getByRole("link", { name: "Pridėtinės vertės mokesčio įstatymo projektas" })).toHaveAttribute(
    "href",
    "?v=-59987",
  );
  await expect(turn.getByRole("link", { name: "Petras Dargis" })).toHaveAttribute("href", "?mp=9");
});

test("vote percentages and member filters work at phone width", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await mockRecord(page);
  await page.goto("/?v=-59987");
  await expect(page.locator("dl")).toContainText("33,3 %");
  await expect(page.locator("dl")).toContainText("66,7 %");
  await page.getByRole("tab", { name: "Pagal Seimo narius" }).click();
  await page.getByRole("searchbox").fill("baskiene");
  const table = page.getByRole("table");
  await expect(table.getByRole("row")).toHaveCount(2);
  await expect(table).toContainText("Rima Baškienė");
  await page.getByRole("combobox").selectOption("uz");
  await expect(table).toContainText("Narių nerasta");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
});

test("published totals remain visible when the individual choices differ", async ({ page }) => {
  await page.route("**/api/votes/45", route => route.fulfill({ json: {
    ...VOTE_VIEW, total_for: 2, total_against: 1,
  }}));
  await page.goto("/?v=45");
  await expect(page.getByText(/Duomenys nesutampa/)).toBeVisible();
  await expect(page.locator("dl dd").first()).toContainText("66,7 %");
  await expect(page.locator("figcaption")).toContainText("už (1)");
});

test("the source reader keeps excerpts, original links and follow-ups together", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const first = SEARCH.artifact.passages[0];
  const second = { ...first, content: "Kitos ištraukos tekstas." };
  await mockApi(page, [
    { type: "turn", id: TURN },
    { ...SEARCH, artifact: { ...SEARCH.artifact, passages: [first, second] } },
    { type: "answer", text: `Keistų antrąją pakopą. [Programa](${PROGRAMME})`, usage: USAGE },
    { type: "sources", items: [{ url: PROGRAMME, label: "2024 m. programa" }] },
  ]);
  await page.goto("/");
  await ask(page, "Ką žadėjo dėl pensijų?");
  const turn = page.getByTestId("turn").first();
  await turn.getByText("Šaltiniai (1)").click();
  await turn.getByRole("button", { name: /Skaityti/ }).click();
  await expect(turn.locator("blockquote")).toHaveText(first.content);
  await turn.getByRole("button", { name: "Kita ištrauka" }).click();
  await expect(turn.locator("blockquote")).toHaveText(second.content);
  await expect(turn.getByRole("link", { name: /Atverti originalą/ })).toHaveAttribute("href", PROGRAMME);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await ask(page, "O ką apie tai sakė vėliau?");
  await expect(page.getByTestId("turn")).toHaveCount(2);
  await expect(turn.locator("blockquote")).toHaveText(second.content);
  await expect(page).toHaveURL(new RegExp(`\\?c=${CONVERSATION}$`));
});

test("site header keeps whole labels across pages and languages", async ({ page }) => {
  await mockApi(page);
  await page.route("**/api/me", r => r.fulfill({ json: {
    signed_in: false, email: null, providers: ["google"], email_codes: true, free_questions: 3, free_left: 2,
  } }));
  for (const route of ["?chat=1", "", "?list=", "?list=3", "?p=apie", "?v=-42", "?mp=3", "?party=ABC&vote=44", `?t=${TURN}`]) {
    await page.goto("/" + route);
    const header = page.locator(".site-header");
    await expect(header.locator(".account-button")).toBeVisible();
    if (route === "?chat=1") {
      await ask(page);
      await expect(header.getByText("JSON")).toBeVisible();
    }
    for (let language = 0; language < 2; language++) {
      for (const width of [320, 375, 701, 866, 1280]) {
        await page.setViewportSize({ width, height: 800 });
        const broken = await header.evaluate(h => {
          const controls = [...h.querySelectorAll(".site-brand, nav > *, .language-switch, .account-button")];
          return controls.filter((el, i) => {
            const r = el.getBoundingClientRect();
            return r.left < 0 || r.right > innerWidth || r.height > 40 || controls.slice(i + 1).some(other => {
              const b = other.getBoundingClientRect();
              return r.left < b.right && r.right > b.left && r.top < b.bottom && r.bottom > b.top;
            });
          }).map(el => el.textContent);
        });
        expect(broken, route + " at " + width).toEqual([]);
        if (route === "?chat=1" && width === 1280)
          expect(await header.evaluate(h => h.getBoundingClientRect().height)).toBeLessThan(90);
      }
      await header.locator(".language-switch").click();
    }
  }
});

test("vote factions open their party profiles, with separate links for the joint faction", async ({ page }) => {
  const codes = ["LSDPF", "TS-LKDF", "NAF", "DFVL", "LSF", "LVŽ-KŠSF", "MSNG", null];
  await page.route("**/api/votes/-59987", route => route.fulfill({ json: {
    ...VOTE_VIEW, fractions: codes.map(fraction => ({ fraction, listed: 1, choices: { uz: 1 } })),
  } }));
  await page.goto("/?v=-59987");
  const table = page.locator(".vote-table");
  await expect(table.getByRole("link")).toHaveCount(7);
  for (const [name, id] of Object.entries({ LSDPF: 3, "TS-LKDF": 13, NAF: 12, DFVL: 11, LSF: 14, LVŽS: 8, "LLRA-KŠS": 17 })) {
    await expect(table.getByRole("link", { name, exact: true })).toHaveAttribute("href", `?list=${id}`);
  }
  const link = table.getByRole("link", { name: "LSDPF" });
  await link.hover();
  await expect(link).toHaveCSS("text-decoration-line", "underline");
  await link.click();
  await expect(page.getByRole("heading", { name: "Lietuvos socialdemokratų partija" })).toBeVisible();
});

test("one saying stays in a popup until the answer arrives", async ({ page }) => {
  await mockApi(page);
  await page.clock.install();
  // The page reads the stream as it comes: steps first, the answer when let go.
  await page.addInitScript(
    (parts) => {
      const real = window.fetch;
      window.fetch = async (input, init) => {
        const url = input instanceof Request ? input.url : String(input);
        if (!url.endsWith("/turns")) return real(input, init);
        const body = new ReadableStream({
          start(out) {
            const send = (text: string) => out.enqueue(new TextEncoder().encode(text));
            send(parts[0]);
            addEventListener("answer-now", () => {
              send(parts[1]);
              out.close();
            });
          },
        });
        return new Response(body, { headers: { "content-type": "text/event-stream" } });
      };
    },
    [sse(STREAM.slice(0, 3)), sse(STREAM.slice(4))],
  );
  await page.goto("/");
  await ask(page);
  const turn = page.getByTestId("turn");
  await expect(turn.getByText("Seimo nario balsavimai")).toBeVisible();
  await expect(turn.getByText("Kol laukiate")).toHaveCount(0);
  const line = turn.locator(".loading-lines blockquote");
  const first = await line.innerText();
  await expect(turn.locator(".loading-lines")).toHaveCSS("position", "fixed");
  await page.clock.fastForward(12000);
  await expect(line).toHaveText(first);

  await page.evaluate(() => dispatchEvent(new Event("answer-now")));
  await expect(turn.getByRole("link", { name: "balsavimo puslapis" })).toBeVisible();
  await expect(line).toHaveCount(0);
});

test("an answer can be rated, with what was wrong", async ({ page }) => {
  await mockApi(page);
  const rated: object[] = [];
  await page.route(`**/api/turns/${TURN}/rating`, (route) => {
    rated.push(route.request().postDataJSON());
    return route.fulfill({ status: rated.length === 1 ? 500 : 204 });
  });
  await page.goto("/");
  await ask(page);
  const rating = page.locator(".answer-rating");
  await rating.getByRole("button", { name: "Ne", exact: true }).click();
  await expect(rating.getByRole("alert")).toBeVisible();
  await rating.getByRole("button", { name: "Ne", exact: true }).click();
  await expect(rating.getByText("Ačiū")).toBeVisible();
  await rating.getByRole("button", { name: "Neišsamu" }).click();
  await expect(rating.getByRole("button")).toHaveCount(0);
  expect(rated).toEqual([{ useful: false }, { useful: false }, { useful: false, reason: "incomplete" }]);
});
