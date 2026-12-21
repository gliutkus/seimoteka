import { expect, type Page, test } from "@playwright/test";

const CONVERSATION = "11111111-1111-4111-8111-111111111111";
const QUESTION = "Kaip balsavo Petras Dargis?";
const VISITOR = {
  signed_in: false,
  is_admin: false,
  email: null,
  free_questions: 3,
  free_left: 1,
  providers: ["google"],
  email_codes: true,
};
const MEMBER = { ...VISITOR, signed_in: true, email: "jonas@example.lt", free_left: null };

/** The API with one free question left, then none, until a code signs in. */
async function mockApi(page: Page, start: object = VISITOR) {
  const state = { account: start, asked: 0, codes: [] as string[] };
  await page.route("**/api/meta", (r) =>
    r.fulfill({
      json: { model: "m", max_question: 1000, last_vote: "2026-09-22", votes: 1, passages: 1, retention_days: 90 },
    }),
  );
  await page.route("**/api/me", (r) => {
    if (r.request().method() === "DELETE") {
      state.account = VISITOR;
      return r.fulfill({ status: 204 });
    }
    return r.fulfill({ json: state.account });
  });
  await page.route("**/api/conversations", (r) =>
    r.fulfill({ status: 201, json: { id: CONVERSATION, created_at: "2026-12-19T10:00:00Z", turns: [] } }),
  );
  await page.route(`**/api/conversations/${CONVERSATION}/turns`, (r) => {
    state.asked += 1;
    if (state.account === VISITOR) state.account = { ...VISITOR, free_left: 0 };
    const usage = { model_calls: 1, input_tokens: 1, output_tokens: 1, cost_usd: 0 };
    const events = [
      { type: "turn", id: CONVERSATION },
      { type: "answer", text: "Atsakymas.", usage },
      { type: "sources", items: [] },
    ];
    return r.fulfill({
      headers: { "content-type": "text/event-stream" },
      body: events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join(""),
    });
  });
  await page.route("**/api/auth/code", (r) => r.fulfill({ json: { token: "t" } }));
  await page.route("**/api/auth/code/verify", (r) => {
    const { code } = r.request().postDataJSON();
    state.codes.push(code);
    if (code !== "012345") return r.fulfill({ status: 400, json: { detail: "wrong_code" } });
    state.account = MEMBER;
    return r.fulfill({ status: 204 });
  });
  return state;
}

async function ask(page: Page) {
  await page.getByLabel("Jūsų klausimas").fill(QUESTION);
  await page.getByRole("button", { name: "Klausti", exact: true }).click();
}

test("after the free questions, a code by email signs in and the question is kept", async ({ page }) => {
  const api = await mockApi(page);
  await page.goto("/");
  await expect(page.getByText("Liko klausimų be registracijos: 1")).toBeVisible();
  await ask(page);
  await expect(page.getByText("Liko klausimų be registracijos: 0")).toBeVisible();
  await ask(page);

  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Be paskyros galima užduoti tiek klausimų: 3.")).toBeVisible();
  expect(api.asked).toBe(1);
  await expect(dialog.getByRole("link", { name: "Tęsti su Google" })).toHaveAttribute(
    "href",
    `/api/auth/google?c=${CONVERSATION}`,
  );
  await dialog.getByLabel("El. paštas").fill("jonas@example.lt");
  await dialog.getByRole("button", { name: "Gauti kodą" }).click();
  const code = dialog.getByLabel("6 skaitmenų kodas");
  await code.fill("999999");
  await expect(dialog.getByRole("alert")).toHaveText("Kodas neteisingas.");
  await code.fill("012 345"); // signs in at the sixth digit
  await expect(dialog).toBeHidden();
  expect(api.codes).toEqual(["999999", "012345"]);

  await expect(page.getByLabel("Jūsų klausimas")).toHaveValue(QUESTION);
  await page.getByRole("button", { name: "Klausti", exact: true }).click();
  await expect(page.getByTestId("turn")).toHaveCount(2);
});

test("a question the server refuses goes back to the box", async ({ page }) => {
  await mockApi(page);
  await page.route(`**/api/conversations/${CONVERSATION}/turns`, (r) =>
    r.fulfill({ status: 401, json: { detail: "sign_in" } }),
  );
  await page.goto("/");
  await ask(page);
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("button", { name: "Užverti" }).click();
  await expect(page.getByLabel("Jūsų klausimas")).toHaveValue(QUESTION);
  await expect(page.getByTestId("turn")).toHaveCount(0);
});

test("the question is still there after a trip to a provider that failed", async ({ page }) => {
  await mockApi(page);
  await page.goto("/");
  await page.getByLabel("Jūsų klausimas").fill(QUESTION);
  await page.goto("/?signin=failed");
  await expect(page.getByRole("dialog").getByRole("alert")).toHaveText(/Prisijungti nepavyko/);
  await expect(page).not.toHaveURL(/signin/);
  await expect(page.getByLabel("Jūsų klausimas")).toHaveValue(QUESTION);
});

test("the account can be deleted from the header", async ({ page }) => {
  await mockApi(page, MEMBER);
  await page.goto("/?p=apie");
  await page.getByLabel("Paskyra · Prisijungta: Jonas").click();
  await expect(page.getByText("Prisijungta: jonas@example.lt")).toBeVisible();
  await page.getByRole("button", { name: "Ištrinti paskyrą" }).click();
  const sure = page.getByRole("dialog", { name: "Jos atkurti nebus galima" });
  await sure.getByRole("button", { name: "Atšaukti" }).click();
  await expect(sure).toHaveCount(0);
  await page.getByLabel("Paskyra · Prisijungta: Jonas").click(); // still signed in
  await page.getByRole("button", { name: "Ištrinti paskyrą" }).click();
  await sure.getByRole("button", { name: "Ištrinti paskyrą" }).click();
  await expect(page.getByRole("button", { name: "Prisijungti", exact: true })).toBeVisible();
});

test("no sign-in is offered where none is set up", async ({ page }) => {
  await mockApi(page, { ...VISITOR, free_questions: null, free_left: null, providers: [], email_codes: false });
  await page.goto("/");
  await expect(page.getByText("Paskutinis balsavimas duomenyse")).toBeVisible();
  await expect(page.getByRole("button", { name: "Prisijungti", exact: true })).toHaveCount(0);
});

test("signed-in header uses initials for ambiguous handles and keeps the address private", async ({ page }) => {
  await mockApi(page, { ...MEMBER, email: "mr.gggg@example.lt" });
  await page.goto("/");
  const summary = page.locator(".account-menu summary");
  await expect(summary).toContainText("MG");
  await expect(summary).toContainText("Prisijungta");
  await expect(summary).not.toContainText("@");
  await page.setViewportSize({ width: 375, height: 812 });
  await expect(summary.locator(".account-avatar")).toBeVisible();
  await summary.click();
  await expect(page.getByText("Prisijungta: mr.gggg@example.lt")).toBeVisible();
});
