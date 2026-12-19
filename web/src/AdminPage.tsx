// The operator's statistics (?p=admin): what people open, where they come from and
// go, how long they stay and what they ask. In English only: one person reads it.
// The API refuses everyone whose address is not in ADMIN_EMAILS.
import { type ReactNode, useEffect, useState } from "react";
import { useAccount } from "./account";
import { ApiError, getReviewers, setReviewer, getStats, type Stats } from "./api/client";
import VoiceProgress from "./VoiceProgress";
import SiteHeader from "./SiteHeader";
import "./admin.css";

const PERIODS = [7, 30, 90];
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
                  {p} days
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

function Report({ stats }: { stats: Stats }) {
  const t = stats.totals;
  return (
    <>
      <dl className="admin-totals">
        <Total name="Page views" value={n(t.views)} note={`${share(t.phone_views, t.views)} on a phone`} />
        <Total name="Arrivals" value={n(t.arrivals)} note="opened from outside the site" />
        <Total name="Questions" value={n(t.questions)} note={`${n(t.failed)} failed`} />
        <Total name="Model cost" value={`$${t.cost_usd.toFixed(2)}`} note={t.questions ? `$${(t.cost_usd / t.questions).toFixed(4)} a question` : ""} />
        <Total name="Accounts" value={n(t.accounts)} note={`${n(t.new_accounts)} new`} />
        <Total name="Used all free questions" value={n(t.free_used_up)} note={`of ${n(t.free_browsers)} browsers without an account`} />
      </dl>
      <div className="admin-grid">
        <Days title="Page views a day" days={stats.days.map((d) => [d.day, d.views])} />
        <Days title="Questions a day" days={stats.days.map((d) => [d.day, d.questions])} />
        <Bars
          title="What people ask about"
          note="A question that needed two kinds of search counts in both."
          rows={stats.kinds.map((k) => [kind(k.name), k.count])}
        />
        <Bars
          title="Where they came from"
          rows={stats.sources.map((s) => [s.name || "Unknown (typed, app or private)", s.count])}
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
        <Bars
          title="How questions ended"
          note={stats.turn_ms.length === 2 ? `Half took longer than ${ms(stats.turn_ms[0])}, one in twenty longer than ${ms(stats.turn_ms[1])}.` : undefined}
          rows={stats.endings.map((e) => [ENDINGS[e.name] ?? e.name, e.count])}
        />
        <Table
          title="Where the time goes"
          note="Steps of the questions above. A tool's time includes the steps it makes inside."
          head={["Step", "Times", "Median", "95%", "Failed", "Cost"]}
          rows={stats.timings.map((t) => [step(t.step), n(t.count), ms(t.median_ms), ms(t.p95_ms), n(t.failed), t.cost_usd ? `$${t.cost_usd.toFixed(4)}` : "–"])}
        />
      </div>
      <Table
        title="Latest questions"
        note="The last 100. Nothing here says who asked."
        head={["When", "Question", "Answered with", "Ended", "Time"]}
        rows={stats.questions.map((q) => [
          new Date(q.asked_at).toLocaleString("lt-LT", { dateStyle: "short", timeStyle: "short" }),
          <span lang="lt">{q.question}</span>,
          q.tools.map(kind).join(", ") || "–",
          <span title={q.error ?? undefined}>{q.status ? (q.error ? `Failed: ${q.error}` : (ENDINGS[q.status] ?? q.status)) : "–"}</span>,
          time(q.seconds),
        ])}
      />
    </>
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
      <h2>{title}</h2>
      {empty ? <p>Nothing yet in this period.</p> : children}
      {note && !empty && <p>{note}</p>}
    </section>
  );
}

function Days({ title, days }: { title: string; days: [string, number][] }) {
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
      <p className="admin-readout">{shown ? `${shown[0]}: ${n(shown[1])}` : `Most: ${n(most)} on ${peak[0]}`}</p>
      <div
        className="admin-days"
        role="img"
        aria-label={`${title}: ${days.map(([day, count]) => `${day} ${count}`).join(", ")}`}
        onPointerLeave={() => setOver(null)}
      >
        {days.map(([day, count], i) => (
          <span
            key={day}
            tabIndex={0}
            aria-label={`${day}: ${n(count)}`}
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
