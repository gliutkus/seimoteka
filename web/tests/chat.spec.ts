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
