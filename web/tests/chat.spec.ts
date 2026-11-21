import { expect, type Page, test } from "@playwright/test";

const CONVERSATION = "11111111-1111-4111-8111-111111111111";
const TURN = "22222222-2222-4222-8222-222222222222";
const VOTE = "https://www.lrs.lt/sip/portal.show?p_r=35727&p_k=1&p_a=sale_bals&p_bals_id=-58679";
const QUESTION = "Kaip balsavo Petras Dargis?";
const ANSWER = `Petras Dargis balsavo „už“. Rezultatas: pritarta [balsavimo puslapis](${VOTE}).`;
const USAGE = { model_calls: 3, input_tokens: 6281, output_tokens: 212, cost_usd: 0.0024 };

const META = {
  model: "google/gemini-2.5-flash",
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
  const tip = page.getByRole("tooltip");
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
