// The operator's statistics (?p=admin): what people open, where they come from and
// go, how long they stay, what they ask and use, and what goes wrong. In English only: one person reads it.
// The API refuses everyone whose address is not in ADMIN_EMAILS.
import { type ReactNode, useEffect, useState } from "react";
import { useAccount } from "./account";
import { ApiError, getReviewers, setReviewer, getStats, type Stats } from "./api/client";
import VoiceProgress from "./VoiceProgress";
import SiteHeader from "./SiteHeader";
import "./admin.css";

const PERIODS = [7, 30, 90, 365];
const PAGES: Record<string, string> = {
  home: "Start page",
  chat: "Chat",
  answer: "Shared answer",
  vote: "Vote",
  mp: "MP",
  parties: "Parties",
  party: "Party at a vote",
  interviews: "Interviews",
  interview: "Interview",
  about: "How it works",
};
const KINDS: Record<string, string> = {
  voting_record: "How an MP voted",
  find_votes: "Votes on a subject",
  voting_agreement: "Two MPs compared",
  fraction_cohesion: "Fraction unity",
  programme_votes: "Programme beside votes",
  search_documents: "Speeches and documents",
  none: "No search (for example, which MP was meant)",
};
const ENDINGS: Record<string, string> = {
  answered: "Answered",
  refused: "Refused by a screen",
  clarified: "Asked which MP was meant",
  withheld: "Withheld: the answer failed a check",
  failed: "Failed",
};
// api/limits.py
const REFUSED: Record<string, string> = {
  sign_in: "Free questions used up",
  too_many_questions: "Too many questions in an hour",
  conversation_full: "Conversation reached its limit",
  daily_limit: "Daily spending limit reached",
  busy: "Still answering their last question",
  too_busy: "Server answering too many at once",
  too_many_codes: "Too many sign-in codes",
};
// api/stats.py, HAPPENINGS
const ACTIONS: Record<string, string> = {
  example_asked: "Asked an example question",
  source_opened: "Opened an answer's source",
  source_read: "Read a source's passage beside the answer",
  downloaded: "Downloaded a conversation",
  answer_link: "Opened an answer's own link",
  language_lt: "Switched to Lithuanian",
  language_en: "Switched to English",
  filtered: "Searched or filtered a party's page",
  tab_promises: "Party tab: promises",
  tab_votes: "Party tab: voting",
  tab_differences: "Party tab: where members differed",
  tab_members: "Party tab: MP activity",
  tab_mandates: "Party tab: mandates and groups",
  tab_projects: "Party tab: projects",
};
const LOADS: Record<string, string> = {
  under_1: "Under 1 s",
  "1_to_2.5": "1–2.5 s",
  "2.5_to_4": "2.5–4 s",
  over_4: "Over 4 s",
};
const REASONS: Record<string, string> = {
  wrong: "Incorrect",
  incomplete: "Incomplete",
  off_topic: "Not what was asked",
  unclear: "Unclear",
};
const DOCUMENTS: Record<string, string> = {
  stenogram: "Stenogram",
  programme: "Programme",
  vtek: "VTEK decision",
  ethics: "Ethics finding",
  bill: "Bill",
  explanatory_note: "Explanatory note",
  youtube_interview: "Interview",
};
// rag/trace.py; a tool's time includes the steps it makes inside.
const STEPS: Record<string, string> = {
  "model:plan": "Model: plan the question",
  "model:rewrite": "Model: rewrite a search",
  "model:answer": "Model: call a tool or answer",
  "model:support": "Model: check the answer's claims",
  "check:question": "Injection check of the question",
  "check:passages": "Injection check of the passages",
  embed: "Embed the search",
  search: "Search the documents",
};
const step = (name: string) => STEPS[name] ?? (name.startsWith("tool:") ? `Tool: ${kind(name.slice(5))}` : name);
const ms = (x: number) => (x < 1000 ? `${x} ms` : `${(x / 1000).toFixed(1)} s`);
const kind = (name: string) => KINDS[name] ?? (name.startsWith("guard:") ? `Refused: ${name.slice(6)}` : name);
const page = (name: string) => PAGES[name] ?? name;
const fault = (name: string) => (name.startsWith("browser:") ? `Browser: ${page(name.slice(8))}` : `Server: ${name.slice(4)}`);
const when = (at: string) => new Date(at).toLocaleString("lt-LT", { dateStyle: "short", timeStyle: "short" });
const n = (x: number) => x.toLocaleString("en-GB");
const share = (part: number, whole: number) => (whole ? `${Math.round((100 * part) / whole)}%` : "–");

function time(seconds: number | null): string {
  if (seconds === null) return "–";
  return seconds < 60 ? `${Math.round(seconds)} s` : `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`;
}

export default function AdminPage() {
  const { account, signIn } = useAccount();
  const [days, setDays] = useState(30);
  const [stats, setStats] = useState<Stats | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const admin = account?.is_admin;

  useEffect(() => {
    if (!admin) return;
    let latest = true;
    getStats(days).then(
      (found) => {
        if (!latest) return;
        setStats(found);
        setProblem(null);
      },
      (e) => latest && setProblem(e instanceof ApiError && e.status === 403 ? "No access." : "Could not load."),
    );
    return () => {
      latest = false;
    };
  }, [admin, days]);

  return (
    <div className="admin-page" lang="en">
      <SiteHeader>
        <a href="?p=review">Interview review</a>
      </SiteHeader>
      <main>
        <div className="admin-title">
          <h1>Statistics</h1>
          {admin && (
            <div role="group" aria-label="Period">
              {PERIODS.map((p) => (
                <button key={p} type="button" aria-pressed={p === days} onClick={() => setDays(p)}>
                  {p === 365 ? "Year" : `${p} days`}
                </button>
              ))}
            </div>
          )}
        </div>
        {account && !admin && (
          <p>
            This page is for the operator.{" "}
            {!account.signed_in && (
              <button type="button" className="admin-link" onClick={signIn}>
                Sign in
              </button>
            )}
          </p>
        )}
        {problem && <p role="alert">{problem}</p>}
        {admin && <Reviewers />}
        {admin && <VoiceProgress />}
        {admin && stats && <Report stats={stats} />}
      </main>
    </div>
  );
}

/** How a number compares with the same number of days before. */
function change(now: number, before: number, days: number): string {
  if (!before) return "";
  const by = Math.round((100 * (now - before)) / before);
  return `${by > 0 ? "+" : ""}${by}% on the ${days} days before`;
}

const lines = (...parts: string[]) => parts.filter(Boolean).join(" · ");

function Report({ stats }: { stats: Stats }) {
  const { totals: t, before, days, budget, searches, freshness } = stats;
  const versus = (now: number, then: number) => change(now, then, days.length);
  const counted = (kind: string, names: Record<string, string>): [string, number][] =>
    stats.counted.filter((c) => c.kind === kind).map((c) => [names[c.name] ?? c.name, c.count]);
  const signin = (name: string) => stats.counted.find((c) => c.kind === "signin" && c.name === name)?.count ?? 0;
  const loads = Object.entries(LOADS).map(([name, label]): [string, number] => [
    label,
    stats.counted.find((c) => c.kind === "load" && c.name === name)?.count ?? 0,
  ]);
  const conversations = stats.lengths.reduce((sum, l) => sum + l.count, 0);
  const single = stats.lengths.find((l) => l.name === "1")?.count ?? 0;
  const rated = t.useful + t.not_useful;
  const daily = (of: (d: Stats["days"][number]) => number | null) =>
    days.map((d): [string, number] => [d.day, of(d) ?? 0]);
  const usd = (x: number) => `$${x.toFixed(x < 1 ? 4 : 2)}`;
  return (
    <>
      <dl className="admin-totals">
        <Total name="Page views" value={n(t.views)} note={lines(`${share(t.phone_views, t.views)} on a phone`, versus(t.views, before.views))} />
        <Total name="Arrivals" value={n(t.arrivals)} note={lines("opened from outside the site", versus(t.arrivals, before.arrivals))} />
        <Total name="Questions" value={n(t.questions)} note={lines(`${n(t.failed)} failed`, versus(t.questions, before.questions))} />
        <Total name="Model cost" value={`$${t.cost_usd.toFixed(2)}`} note={lines(t.questions ? `$${(t.cost_usd / t.questions).toFixed(4)} a question` : "", versus(t.cost_usd, before.cost_usd))} />
        <Total name="Spent in the last 24 hours" value={`$${budget.spent_usd.toFixed(2)}`} note={budget.limit_usd ? `${share(budget.spent_usd, budget.limit_usd)} of the $${budget.limit_usd.toFixed(2)} limit` : "no limit set"} />
        <Total name="Found useful" value={share(t.useful, rated)} note={rated ? `of ${n(rated)} rated answers` : "no answer rated yet"} />
        <Total name="Accounts" value={n(t.accounts)} note={`${n(t.new_accounts)} new`} />
        <Total name="Used all free questions" value={n(t.free_used_up)} note={`of ${n(t.free_browsers)} browsers without an account`} />
        <Total name="Asked a follow-up" value={share(conversations - single, conversations)} note={`of ${n(conversations)} conversations`} />
      </dl>

      <Group title="Visits">
        <Days title="Page views a day" days={daily((d) => d.views)} />
        <Hours hours={stats.hours} />
        <Bars
          title="Where they came from"
          rows={stats.sources.map((s) => [s.name || "Unknown (typed, app or private)", s.count])}
        />
        <Bars
          title="Tagged links"
          note="Add ?utm_campaign=name to a link you share to see it here."
          rows={stats.campaigns.map((c) => [c.name, c.count])}
        />
        <Table
          title="Time on each page"
          note="Half of the views were longer than this. Only while the page was on screen."
          head={["Page", "Views", "Median time"]}
          rows={stats.pages.map((p) => [page(p.page), n(p.views), time(p.seconds)])}
        />
        <Bars
          title="Where they go next"
          rows={stats.steps.map((s) => [`${page(s.from_page)} → ${page(s.page)}`, s.count])}
        />
        <Table
          title="Most opened votes, MPs and parties"
          head={["Page", "What", "Views"]}
          rows={stats.items.map((i) => [
            page(i.page),
            <a href={`?${{ vote: "v", mp: "mp", interview: "interview" }[i.page] ?? "list"}=${i.item}`}>{i.name ?? i.item}</a>,
            n(i.count),
          ])}
        />
        <Bars title="Links opened to other sites" rows={stats.links_out.map((l) => [l.name, l.count])} />
        <Bars title="What they use" note="Filters count once each time a page is opened." rows={counted("action", ACTIONS)} />
      </Group>

      <Group title="Questions and answers">
        <Days title="Questions a day" days={daily((d) => d.questions)} />
        <Bars
          title="Questions turned away"
          note="Someone tried to ask or sign in and a limit stopped them."
          rows={counted("refused", REFUSED)}
        />
        <Bars
          title="What people ask about"
          note="A question that needed two kinds of search counts in both."
          rows={stats.kinds.map((k) => [kind(k.name), k.count])}
        />
        <Bars
          title="Questions in a conversation"
          rows={stats.lengths.map((l) => [l.name === "1" ? "1 question" : `${l.name.replace("-", "–")} questions`, l.count])}
        />
        <Bars
          title="How questions ended"
          note={stats.turn_ms.length === 2 ? `Half took longer than ${ms(stats.turn_ms[0])}, one in twenty longer than ${ms(stats.turn_ms[1])}.` : undefined}
          rows={stats.endings.map((e) => [ENDINGS[e.name] ?? e.name, e.count])}
        />
        <Bars
          title="Searches of speeches and documents"
          rows={searches.questions ? [
            ["Questions that searched them", searches.questions],
            ["Found nothing", searches.nothing_found],
            ["Matched words only: search by meaning did not work", searches.words_only],
          ] : []}
        />
        <Table
          title="Documents found most often"
          note="By how many questions' searches returned them."
          head={["Kind", "Document", "Questions"]}
          rows={stats.documents.map((d) => [
            DOCUMENTS[d.doc_type] ?? d.doc_type,
            <a href={d.url} target="_blank" rel="noopener noreferrer" lang="lt">{d.title ?? d.url}</a>,
            n(d.count),
          ])}
        />
        <Table
          title="Answers rated not useful"
          note="The last 50. Nothing here says who rated them."
          head={["When", "Question", "Why"]}
          rows={stats.rated_down.map((r) => [
            when(r.rated_at),
            <a href={`?t=${r.turn_id}`} lang="lt">{r.question}</a>,
            r.reason ? (REASONS[r.reason] ?? r.reason) : "–",
          ])}
        />
      </Group>

      <Group title="Cost and speed">
        <Days title="Model cost a day" days={daily((d) => d.cost_usd)} format={usd} />
        <Days title="Median answer time a day" days={daily((d) => d.median_ms)} format={ms} />
        <Table
          title="Models"
          note="The fallback answers when the main model fails."
          head={["Model", "Calls", "Failed", "Tokens in", "Tokens out", "Cost"]}
          rows={stats.models.map((m) => [
            m.fallback ? `${m.model} (fallback)` : m.model,
            n(m.calls), n(m.failed), n(m.input_tokens), n(m.output_tokens), usd(m.cost_usd),
          ])}
        />
        <Table
          title="Where the time goes"
          note="Steps of the questions above. A tool's time includes the steps it makes inside."
          head={["Step", "Times", "Median", "95%", "Failed", "Cost"]}
          rows={stats.timings.map((t) => [step(t.step), n(t.count), ms(t.median_ms), ms(t.p95_ms), n(t.failed), t.cost_usd ? `$${t.cost_usd.toFixed(4)}` : "–"])}
        />
      </Group>

      <Group title="Accounts">
        <Days title="New accounts a day" days={daily((d) => d.accounts)} />
        <Bars
          title="Signing in"
          note="Opened by choice, or because the free questions ran out. Signing in again counts again."
          rows={([
            ["Dialog opened", signin("opened") + signin("opened_used_up")],
            ["Of these, free questions used up", signin("opened_used_up")],
            ["Code sent by email", signin("code_sent")],
            ["Signed in with a code", signin("email")],
            ["Signed in with Google", signin("google")],
            ["Signed in with Microsoft", signin("microsoft")],
            ["Signed in with Facebook", signin("facebook")],
          ] as [string, number][]).filter(([, count]) => count > 0)}
        />
      </Group>

      <Group title="Health of the site">
        <Days title="Failed questions a day" days={daily((d) => d.failed)} />
        <Bars title="Errors" note="In people's browsers, by page, and in the server, by address." rows={counted("error", {}).map(([name, count]) => [fault(name), count])} />
        <Bars title="How long pages take to load" rows={loads.some(([, count]) => count) ? loads : []} />
        <Table
          title="The record"
          head={["What", "Now"]}
          rows={[
            ["Latest vote", freshness.last_vote ?? "–"],
            ["Latest stenogram", freshness.last_stenogram ?? "–"],
            ["Passages to search", n(freshness.passages)],
            ["Passages search by meaning misses", n(freshness.not_embedded)],
            ["Word statistics rebuilt", freshness.indexed_at ? when(freshness.indexed_at) : "–"],
          ]}
        />
      </Group>

      <Table
        title="Latest questions"
        note="The last 100. Nothing here says who asked."
        head={["When", "Question", "Answered with", "Ended", "Time"]}
        rows={stats.questions.map((q) => [
          when(q.asked_at),
          <span lang="lt">{q.question}</span>,
          q.tools.map(kind).join(", ") || "–",
          <span title={q.error ?? undefined}>{q.status ? (q.error ? `Failed: ${q.error}` : (ENDINGS[q.status] ?? q.status)) : "–"}</span>,
          time(q.seconds),
        ])}
      />
    </>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <>
      <h2 className="admin-group">{title}</h2>
      <div className="admin-grid">{children}</div>
    </>
  );
}

const WEEK = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** Page views by weekday and hour: the darker, the more. */
function Hours({ hours }: { hours: Stats["hours"] }) {
  const [over, setOver] = useState<string | null>(null);
  const at = new Map(hours.map((h) => [`${h.weekday}-${h.hour}`, h]));
  const most = Math.max(0, ...hours.map((h) => h.views));
  const said = (key: string) => {
    const [day, hour] = key.split("-").map(Number);
    const found = at.get(key);
    return `${WEEK[day - 1]} ${String(hour).padStart(2, "0")}:00: ${n(found?.views ?? 0)} views, ${n(found?.questions ?? 0)} questions`;
  };
  const peak = hours.find((h) => h.views === most);
  return (
    <Panel title="When they visit" note="Page views by hour, in Vilnius." empty={!most || !peak}>
      <p className="admin-readout">{over ? said(over) : peak && `Most: ${said(`${peak.weekday}-${peak.hour}`)}`}</p>
      <table className="admin-hours" onPointerLeave={() => setOver(null)}>
        <thead>
          <tr>
            <td />
            {[0, 6, 12, 18].map((hour) => (
              <th key={hour} scope="colgroup" colSpan={6}>{String(hour).padStart(2, "0")}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {WEEK.map((name, i) => (
            <tr key={name}>
              <th scope="row">{name}</th>
              {Array.from({ length: 24 }, (_, hour) => {
                const key = `${i + 1}-${hour}`;
                const views = at.get(key)?.views ?? 0;
                return (
                  <td key={hour} aria-label={said(key)} onPointerEnter={() => setOver(key)} onPointerDown={() => setOver(key)}>
                    <i style={views ? { background: `color-mix(in srgb, var(--accent) ${Math.round(15 + (85 * views) / most)}%, white)` } : undefined} />
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

function Total({ name, value, note }: { name: string; value: string; note: string }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{value}</dd>
      <dd>{note}</dd>
    </div>
  );
}

function Panel({ title, note, empty, children }: { title: string; note?: string; empty: boolean; children: ReactNode }) {
  return (
    <section>
      <h3>{title}</h3>
      {empty ? <p>Nothing yet in this period.</p> : children}
      {note && !empty && <p>{note}</p>}
    </section>
  );
}

function Days({ title, days, format = n }: { title: string; days: [string, number][]; format?: (x: number) => string }) {
  const [over, setOver] = useState<number | null>(null);
  const most = days.length ? Math.max(...days.map(([, count]) => count)) : 0;
  const peak = days.find(([, count]) => count === most);
  if (!days.length || most === 0 || !peak) {
    return (
      <Panel title={title} empty>
        {null}
      </Panel>
    );
  }
  const shown = over === null ? null : days[over];
  return (
    <Panel title={title} empty={false}>
      <p className="admin-readout">{shown ? `${shown[0]}: ${format(shown[1])}` : `Most: ${format(most)} on ${peak[0]}`}</p>
      <div
        className="admin-days"
        role="img"
        aria-label={`${title}: ${days.map(([day, count]) => `${day} ${format(count)}`).join(", ")}`}
        onPointerLeave={() => setOver(null)}
      >
        {days.map(([day, count], i) => (
          <span
            key={day}
            tabIndex={0}
            aria-label={`${day}: ${format(count)}`}
            onPointerEnter={() => setOver(i)}
            onPointerDown={() => setOver(i)}
            onFocus={() => setOver(i)}
            onBlur={() => setOver(null)}
          >
            <i style={{ height: `${(100 * count) / most}%` }} />
          </span>
        ))}
      </div>
      <div className="admin-axis">
        <span>{days[0][0]}</span>
        <span>{days[days.length - 1][0]}</span>
      </div>
    </Panel>
  );
}

function Bars({ title, note, rows }: { title: string; note?: string; rows: [string, number][] }) {
  const most = Math.max(1, ...rows.map(([, count]) => count));
  return (
    <Panel title={title} note={note} empty={rows.length === 0}>
      <ul className="admin-bars">
        {rows.map(([name, count]) => (
          <li key={name}>
            <span>{name}</span>
            <b>{n(count)}</b>
            <i style={{ width: `${(100 * count) / most}%` }} />
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function Table({ title, note, head, rows }: { title: string; note?: string; head: string[]; rows: ReactNode[][] }) {
  return (
    <Panel title={title} note={note} empty={rows.length === 0}>
      <div className="admin-table">
        <table>
          <thead>
            <tr>
              {head.map((name) => (
                <th key={name} scope="col">
                  {name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((cells, i) => (
              <tr key={i}>
                {cells.map((cell, j) => (
                  <td key={j}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

function Reviewers() {
  const [emails, setEmails] = useState<string[]>([]);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  async function change(address?: string, enabled = false) {
    setBusy(true);
    setMessage("");
    try {
      if (address) {
        await setReviewer(address, enabled);
        if (enabled) setEmail("");
      }
      setEmails(await getReviewers());
      if (address) setMessage(enabled ? "Access granted." : "Access revoked.");
    } catch (error) {
      setMessage(error instanceof ApiError && error.status === 404
        ? "No account found. Ask them to sign in with that email first."
        : error instanceof ApiError && error.status === 409
          ? "This account already has administrator access."
          : "Could not update the reviewer list. Reload to check access.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <details className="mb-5" onToggle={(e) => { if (e.currentTarget.open) void change(); }}>
      <summary className="cursor-pointer font-semibold">Voice reviewers</summary>
      <section className="mt-2">
        <p>Reviewers can ask questions without hourly or conversation limits and save speaker names for your approval. The daily spending cap still applies.</p>
        <form className="my-4 flex flex-wrap gap-3" onSubmit={(e) => { e.preventDefault(); void change(email, true); }}>
          <input className="rounded-lg border p-2" aria-label="Account email" placeholder="Account email" type="email" required maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} />
          <button className="admin-link" disabled={busy}>Grant access</button>
        </form>
        {emails.map((address) => (
          <div className="flex flex-wrap gap-3 py-1" key={address}>
            <span className="break-all">{address}</span>
            <button className="admin-link" disabled={busy} onClick={() => void change(address, false)}>Revoke access</button>
          </div>
        ))}
        <p role="status">{busy ? "Updating…" : message}</p>
      </section>
    </details>
  );
}
