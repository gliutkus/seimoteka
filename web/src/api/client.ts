// The API, typed from its OpenAPI schema (schema.d.ts, made by `npm run types`).
import type { components } from "./schema";

type Schemas = components["schemas"];
export type Conversation = Schemas["ConversationView"];
export type StoredTurn = Schemas["TurnView"];
export type Meta = Schemas["Meta"];
export type Account = Schemas["Account"];
export type VoiceCoverage = Schemas["VoiceCoverage"];
export type Stats = Schemas["Stats"];
export type Source = Schemas["Source"];
export type Usage = Schemas["Usage"];
export type VoteView = Schemas["VoteView"];
export type VoteExplanation = Schemas["VoteExplanation"];
export type MemberChoice = Schemas["MemberChoice"];
export type RosterEntry = Schemas["RosterEntry"];
export type MpCard = Schemas["MpCard"];
export type MpProfile = Schemas["MpProfile"];
export type Speech = Schemas["Speech"];
export type Interview = Schemas["Interview"];
export type ReviewOverview = Schemas["Overview"];
export type ReviewVideo = Schemas["ReviewVideo"];
export type ArchiveVideo = Schemas["ArchiveVideo"];
export type Recurring = Schemas["Recurring"];
export type Bulk = Schemas["Bulk"];
export type Publish = Schemas["Publish"];
export type MachineActivity = Schemas["MachineActivity"];
export type AutoVideo = Schemas["AutoVideo"];
export type RecordVote = Schemas["RecordVote"];
export type Promises = Schemas["Promises"];
// Every event a turn's stream can carry, discriminated by "type".
export type TurnEvent = StoredTurn["events"][number] | Schemas["TurnStarted"] | Schemas["Sources"] | Schemas["Failed"];

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function json<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const detail = typeof body.detail === "string" ? body.detail : response.statusText;
    throw new ApiError(response.status, detail);
  }
  return response.json() as Promise<T>;
}

export async function newConversation(): Promise<Conversation> {
  return json(await fetch("/api/conversations", { method: "POST" }));
}

export async function getConversation(id: string): Promise<Conversation> {
  return json(await fetch(`/api/conversations/${encodeURIComponent(id)}`));
}

export async function getTurn(id: string): Promise<StoredTurn> {
  return json(await fetch(`/api/turns/${encodeURIComponent(id)}`));
}

export type Reason = NonNullable<Schemas["Rating"]["reason"]>;

export async function rateAnswer(id: string, useful: boolean, reason?: Reason): Promise<void> {
  const response = await fetch(`/api/turns/${encodeURIComponent(id)}/rating`, post({ useful, reason }));
  if (!response.ok) await json(response);
}

export async function getVote(id: number): Promise<VoteView> {
  return json(await fetch(`/api/votes/${id}`));
}

export async function getProfile(id: number): Promise<MpProfile> {
  return json(await fetch(`/api/mps/${id}`));
}

// Cards and the roster are asked for on hover, often several times: each is
// fetched once per page load. A failed fetch is forgotten, so it can be retried.
const cards = new Map<number, Promise<MpCard>>();
export function getCard(id: number): Promise<MpCard> {
  let found = cards.get(id);
  if (!found) {
    found = fetch(`/api/mps/${id}/card`).then((r) => json<MpCard>(r));
    found.catch(() => cards.delete(id));
    cards.set(id, found);
  }
  return found;
}

let roster: Promise<RosterEntry[]> | null = null;
export function getRoster(): Promise<RosterEntry[]> {
  if (!roster) {
    roster = fetch("/api/mps").then((r) => json<RosterEntry[]>(r));
    roster.catch(() => {
      roster = null;
    });
  }
  return roster;
}

export async function getPromises(list: number): Promise<Promises> {
  return json(await fetch(`/api/promises/${list}`));
}

export async function getMeta(): Promise<Meta> {
  return json(await fetch("/api/meta"));
}

export async function getAccount(): Promise<Account> {
  return json(await fetch("/api/me"));
}

export async function getStats(days: number): Promise<Stats> {
  return json(await fetch(`/api/admin/stats?days=${days}`));
}

const post = (body: object): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export async function getInterviews(): Promise<Interview[]> {
  return json(await fetch("/api/interviews"));
}

// The operator's review of interviews. What a change answers is not needed by
// most callers, which load the page's state again.
const REVIEW = "/api/admin/interviews";

export async function getReview<T>(path = ""): Promise<T> {
  return json(await fetch(REVIEW + path));
}

export async function suggestVoices(id: string): Promise<Record<string, string>> {
  return json(await fetch(`${REVIEW}/${encodeURIComponent(id)}/suggestions`, { method: "POST" }));
}

export async function changeReview(path: string, body: object = {}, method = "POST"): Promise<void> {
  const response = await fetch(REVIEW + path, { ...post(body), method });
  if (!response.ok) await json(response);
}

export const clipUrl = (id: string, start: number, end: number) =>
  `${REVIEW}/${encodeURIComponent(id)}/clip?start=${start}&end=${end}`;

export async function sendCode(email: string, lang: "lt" | "en"): Promise<Schemas["CodeSent"]> {
  return json(await fetch("/api/auth/code", post({ email, lang })));
}

/** Signs in: the session is a cookie the page cannot read. */
export async function verifyCode(token: string, code: string): Promise<void> {
  const response = await fetch("/api/auth/code/verify", post({ token, code }));
  if (!response.ok) await json(response);
}

export async function logOut(): Promise<void> {
  const response = await fetch("/api/auth/logout", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
  if (!response.ok) await json(response);
}

export async function deleteAccount(): Promise<void> {
  const response = await fetch("/api/me", { method: "DELETE" });
  if (!response.ok) await json(response);
}

export function exportUrl(id: string, format: "md" | "json"): string {
  return `/api/conversations/${encodeURIComponent(id)}/export?format=${format}`;
}

/**
 * Ask a question and call `onEvent` for each event of the answer as it comes.
 * The answer is a server-sent event stream from a POST, which `EventSource`
 * cannot send, so it is read from `fetch`: blocks separated by a blank line,
 * each `data:` line JSON; lines starting with ":" are keep-alive comments.
 */
export async function askQuestion(
  conversationId: string,
  question: string,
  onEvent: (event: TurnEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`/api/conversations/${encodeURIComponent(conversationId)}/turns`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify({ question }),
    signal,
  });
  if (!response.ok || !response.body) {
    await json(response);
    throw new ApiError(response.status, "No answer stream.");
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    const blocks = buffer.split(/\r?\n\r?\n/);
    buffer = blocks.pop() ?? "";
    for (const block of blocks) {
      const event = parseBlock(block);
      if (event) onEvent(event);
    }
  }
  const last = parseBlock(buffer);
  if (last) onEvent(last);
}

export function parseBlock(block: string): TurnEvent | null {
  const data = block
    .split(/\r?\n/)
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).replace(/^ /, ""));
  if (!data.length) return null;
  try {
    return JSON.parse(data.join("\n")) as TurnEvent;
  } catch {
    return null;
  }
}

export async function getReviewers(): Promise<string[]> {
  return json(await fetch("/api/admin/reviewers"));
}

export async function setReviewer(email: string, enabled: boolean): Promise<void> {
  const response = await fetch("/api/admin/reviewers", post({ email, enabled }));
  if (!response.ok) await json(response);
}
