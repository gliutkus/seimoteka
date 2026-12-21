// Counts pages for the operator's statistics (api/stats.py): the kind of page,
// what it was opened from, and how long it was visible; and, as plain numbers for the
// day, buttons used, errors and loading times. Nothing is stored in the
// browser and nothing says who is reading. A browser that asks not to be tracked
// (Global Privacy Control, Do Not Track) sends nothing.

type Page = "home" | "chat" | "answer" | "vote" | "mp" | "parties" | "party" | "interviews" | "interview" | "about" | "admin";

/** The page an address shows, as main.tsx chooses it. A conversation's or an
 * answer's id is never reported. */
export function pageOf(search: string): { page: Page; item?: string } {
  const params = new URLSearchParams(search);
  const id = (name: string) => (/^-?[1-9]\d*$/.test(params.get(name) ?? "") ? params.get(name)! : undefined);
  if (params.get("t")) return { page: "answer" };
  if (id("v")) return { page: "vote", item: id("v") };
  if (Number(id("mp")) > 0) return { page: "mp", item: id("mp") };
  if (params.has("list")) return { page: "parties", item: id("list") };
  if (params.has("party")) return { page: "party" };
  if (params.get("p") === "apie") return { page: "about" };
  const interview = params.get("interview");
  if (interview) return { page: "interview", item: /^[\w-]{11}$/.test(interview) ? interview : undefined };
  if (params.get("p") === "interviu") return { page: "interviews" };
  // The operator's pages are not counted.
  if (["admin", "review", "bulk"].includes(params.get("p") ?? "")) return { page: "admin" };
  return { page: params.has("c") || params.has("chat") ? "chat" : "home" };
}

const allowed =
  !navigator.webdriver &&
  navigator.doNotTrack !== "1" &&
  !(navigator as Navigator & { globalPrivacyControl?: boolean }).globalPrivacyControl;

let current: { id: string; page: Page; shownAt: number | null; seconds: number } | null = null;

const send = (path: string, body: object) =>
  navigator.sendBeacon(path, new Blob([JSON.stringify(body)], { type: "application/json" }));

// Not randomUUID: it is missing on a plain-http address other than localhost.
const newId = () =>
  [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join("");

/** Where this load came from: a page of this site, another site, or unknown. */
function origin(): { from_page?: Page; source?: string; campaign?: string } {
  const [entry] = performance.getEntriesByType("navigation") as PerformanceNavigationTiming[];
  // A reload keeps the first referrer, but nobody arrived again.
  if (entry?.type === "reload") return { from_page: pageOf(window.location.search).page };
  const params = new URLSearchParams(window.location.search);
  const tag = (params.get("utm_campaign") ?? params.get("utm_source") ?? "").toLowerCase();
  const campaign = /^[a-z0-9_.-]{1,40}$/.test(tag) ? tag : undefined;
  if (!document.referrer) return { campaign };
  try {
    const from = new URL(document.referrer);
    if (from.origin === window.location.origin) return { from_page: pageOf(from.search).page };
    return /^https?:$/.test(from.protocol) ? { source: from.hostname, campaign } : { campaign };
  } catch {
    return { campaign };
  }
}

function pause() {
  if (!current || current.shownAt === null) return;
  current.seconds += (performance.now() - current.shownAt) / 1000;
  current.shownAt = null;
  send(`/api/views/${current.id}/seconds`, { seconds: Math.round(current.seconds) });
}

function resume() {
  if (document.visibilityState === "visible" && current && current.shownAt === null) current.shownAt = performance.now();
}

/** Count the page now shown; called again for the same page it does nothing. */
export function track(page: Page = pageOf(window.location.search).page) {
  if (!allowed || current?.page === page || page === "admin") return;
  const previous = current?.page;
  pause();
  const item = pageOf(window.location.search).item;
  const id = newId();
  const visible = document.visibilityState === "visible";
  current = { id, page, shownAt: visible ? performance.now() : null, seconds: 0 };
  send("/api/views", {
    id,
    page,
    item,
    phone: window.matchMedia("(max-width: 700px)").matches,
    ...(previous ? { from_page: previous } : origin()),
  });
}

type Kind = "action" | "signin" | "error" | "load";

/** Count that something happened today: the names are in api/stats.py (HAPPENINGS). */
export function happened(kind: Kind, name: string) {
  if (allowed && pageOf(window.location.search).page !== "admin") send("/api/happenings", { kind, name });
}

const done = new Set<string>();
/** The same, once while the page is open: typing in a filter is one use of it. */
export function happenedOnce(kind: Kind, name: string) {
  if (done.has(name)) return;
  done.add(name);
  happened(kind, name);
}

/** An error on this page. Its text can hold what someone typed, so it is not sent. */
export function broke() {
  happenedOnce("error", `browser:${pageOf(window.location.search).page}`);
}

/** How long the page took to load, unless it loaded unseen, which browsers slow down. */
function countLoading() {
  const [entry] = performance.getEntriesByType("navigation") as PerformanceNavigationTiming[];
  if (!entry || document.visibilityState !== "visible") return;
  const seconds = entry.loadEventEnd / 1000;
  if (seconds <= 0) return;
  happened("load", seconds < 1 ? "under_1" : seconds < 2.5 ? "1_to_2.5" : seconds < 4 ? "2.5_to_4" : "over_4");
}

/** Links in an answer that say whether people check it, take it or pass it on. */
function linkUsed(link: HTMLAnchorElement) {
  if (/^\/api\/conversations\/.*\/export$/.test(link.pathname)) return "downloaded";
  if (link.closest(".answer-foot")) return "answer_link";
  return link.closest(".chat-answer") && link.host !== window.location.host ? "source_opened" : null;
}

/** Listen for leaving, coming back and links to other sites. Called once. */
export function startTracking() {
  if (!allowed) return;
  document.addEventListener("visibilitychange", () => (document.visibilityState === "hidden" ? pause() : resume()));
  window.addEventListener("pagehide", pause);
  window.addEventListener("pageshow", resume);
  // loadEventEnd is set only after the load event's listeners have run.
  window.addEventListener("load", () => setTimeout(countLoading, 0));
  // Errors of browser extensions come from other addresses.
  window.addEventListener("error", (event) => {
    if (event.filename.startsWith(window.location.origin)) broke();
  });
  window.addEventListener("unhandledrejection", (event) => {
    if (event.reason?.name !== "AbortError") broke();
  });
  document.addEventListener("click", (event) => {
    const link = event.target instanceof Element ? event.target.closest("a") : null;
    const used = link && linkUsed(link);
    if (used) happened("action", used);
    if (!current || !link || !/^https?:$/.test(link.protocol) || link.host === window.location.host) return;
    send("/api/views", {
      id: newId(),
      page: "out",
      item: link.hostname,
      from_page: current.page,
    });
  });
}
