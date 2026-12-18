// A vote's own page (?v=<id>) and an MP's profile (?mp=<id>): the record, laid
// out for people, with every figure's definition and a link to the Seimas
// page it comes from.
import { type ReactNode, useEffect, useState } from "react";
import { ApiError, getProfile, getVote, type MpProfile, type Speech, type VoteView } from "./api/client";
import { MpPortrait } from "./MpPortrait";
import { Hemicycle } from "./Hemicycle";
import { LanguageSwitch, useLang } from "./i18n";
import { CHOICE_COLORS, MpName, percent } from "./mp";

function Frame({ children }: { children: ReactNode }) {
  const { t } = useLang();
  return (
    <div className="mx-auto max-w-3xl space-y-6 px-4 pb-12">
      <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2 pt-6">
        <p className="text-2xl font-semibold">
          <a href="/">{t.text.title}</a>
        </p>
        <nav className="flex flex-wrap gap-x-4 text-sm">
          <a href="/" className="text-blue-700 underline">
            {t.text.askYourOwn}
          </a>
          <LanguageSwitch />
        </nav>
      </header>
      <main className="space-y-6">{children}</main>
    </div>
  );
}

function useLoad<T>(load: () => Promise<T>, key: number) {
  const [data, setData] = useState<T | null>(null);
  const [problem, setProblem] = useState<"missing" | "failed" | null>(null);
  useEffect(() => {
    load().then(setData, (error) => setProblem(error instanceof ApiError && error.status === 404 ? "missing" : "failed"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return { data, problem };
}

const link = "text-blue-700 underline";

function External({ href, children }: { href: string | null | undefined; children: ReactNode }) {
  if (!href || !/^https?:\/\//.test(href)) return null;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className={link}>
      {children}
    </a>
  );
}

// ------------------------------------------------------------------ a vote

function TallyBar({ vote }: { vote: VoteView }) {
  const { t } = useLang();
  const parts = [
    ["uz", vote.kind === "alternative" ? "a" : "uz", vote.total_for],
    ["susilaike", "susilaike", vote.total_abstain],
    ["pries", vote.kind === "alternative" ? "b" : "pries", vote.total_against],
  ] as const;
  const sum = parts.reduce((a, [, , n]) => a + n, 0) || 1;
  return (
    <div className="space-y-1">
      <div className="flex justify-between text-sm font-semibold">
        {parts.map(([, choice, n]) => (
          <span key={choice} style={{ color: CHOICE_COLORS[choice] }}>
            {t.choices[choice]} {n}
          </span>
        ))}
      </div>
      <div className="flex h-3 overflow-hidden rounded-full bg-gray-100" aria-hidden="true">
        {parts.map(([, choice, n]) => (
          <div key={choice} style={{ width: `${(100 * n) / sum}%`, background: CHOICE_COLORS[choice] }} />
        ))}
      </div>
    </div>
  );
}

export function VotePage({ id }: { id: number }) {
  const { t } = useLang();
  const r = t.record;
  const { data: vote, problem } = useLoad(() => getVote(id), id);
  const [view, setView] = useState<"fraction" | "member">("fraction");
  if (problem) return <Frame><p role="alert" className="text-red-700">{problem === "missing" ? r.noSuchVote : r.failed}</p></Frame>;
  if (!vote) return <Frame><p className="text-gray-500">{r.loading}</p></Frame>;
  const choices = ["uz", "a", "susilaike", "b", "pries", "nebalsavo"].filter((c) =>
    vote.fractions.some((f) => f.choices[c]),
  );
  return (
    <Frame>
      <section className="space-y-2">
        <p className="text-sm text-gray-500">
          {r.vote} · {vote.voted_at}
          {vote.stage && ` · ${vote.stage}`}
          {vote.bill_number && ` · ${vote.bill_number}`}
        </p>
        <h1 className="text-xl font-semibold">{vote.subject ?? r.noSubject}</h1>
        {vote.kind === "alternative" ? (
          <p className="text-sm text-gray-700">
            A: {vote.formulation_a} · B: {vote.formulation_b}
          </p>
        ) : (
          vote.formulation && <p className="text-sm text-gray-700">{vote.formulation}</p>
        )}
        <p className="text-lg font-semibold uppercase">{vote.result ?? "–"}</p>
        <External href={vote.source}>{r.official}</External>
        {vote.record_source === "portal" && (
          <p role="note" className="text-sm text-gray-600">
            {r.portalNote}
          </p>
        )}
      </section>
      <TallyBar vote={vote} />
      <Hemicycle vote={vote} />
      <p className="text-xs text-gray-500">
        {r.layoutNote} {r.notVotedNote}
      </p>
      <div className="flex gap-2 text-sm" role="tablist">
        {(["fraction", "member"] as const).map((v) => (
          <button
            key={v}
            type="button"
            role="tab"
            aria-selected={view === v}
            onClick={() => setView(v)}
            className={`rounded-lg px-3 py-1 ${view === v ? "bg-blue-700 text-white" : "bg-gray-100 text-gray-700"}`}
          >
            {v === "fraction" ? r.byFraction : r.byMember}
          </button>
        ))}
      </div>
      <div className="overflow-x-auto rounded-lg border border-gray-200">
        {view === "fraction" ? (
          <table className="w-full text-sm" aria-label={r.byFraction}>
            <thead className="bg-gray-50 text-left text-gray-600">
              <tr>
                <th className="px-2 py-1 font-medium">{t.results.fraction}</th>
                <th className="px-2 py-1 text-right font-medium">{r.listed}</th>
                {choices.map((c) => (
                  <th key={c} className="px-2 py-1 text-right font-medium">
                    {t.choices[c]}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {vote.fractions.map((f) => (
                <tr key={f.fraction ?? ""} className="border-t border-gray-100">
                  <td className="px-2 py-1">{f.fraction ?? r.noFraction}</td>
                  <td className="px-2 py-1 text-right tabular-nums">{f.listed}</td>
                  {choices.map((c) => (
                    <td key={c} className="px-2 py-1 text-right tabular-nums">
                      {f.choices[c] ?? 0}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <table className="w-full text-sm" aria-label={r.byMember}>
            <thead className="bg-gray-50 text-left text-gray-600">
              <tr>
                <th className="px-2 py-1 font-medium">{t.results.mp}</th>
                <th className="px-2 py-1 font-medium">{t.results.fraction}</th>
                <th className="px-2 py-1 font-medium">{t.results.choice}</th>
              </tr>
            </thead>
            <tbody>
              {vote.members.map((m) => (
                <tr key={m.mp_id} className="border-t border-gray-100">
                  <td className="px-2 py-1">
                    <MpName id={m.mp_id} name={m.name} />
                  </td>
                  <td className="px-2 py-1">{m.fraction ?? r.noFraction}</td>
                  <td className="px-2 py-1">
                    <span className="inline-flex items-center gap-1">
                      <span className="h-2 w-2 rounded-full" style={{ background: CHOICE_COLORS[m.choice] }} />
                      {t.choices[m.choice] ?? m.choice}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </Frame>
  );
}

// ------------------------------------------------------------------ an MP

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h2 className="font-medium">{title}</h2>
      {children}
    </section>
  );
}

function Speeches({ items, empty }: { items: Speech[]; empty: string }) {
  if (!items.length) return <p className="text-sm text-gray-500">{empty}</p>;
  return (
    <ul className="space-y-3">
      {items.map((s, i) => (
        <li key={i} className="text-sm">
          <p className="text-gray-500">
            {s.date} · <External href={s.source}>{s.title}</External>
          </p>
          {s.section && <p className="text-xs text-gray-500">{s.section}</p>}
          <p className="text-gray-800">„{s.excerpt}“</p>
        </li>
      ))}
    </ul>
  );
}

export function MpPage({ id }: { id: number }) {
  const { t, lang } = useLang();
  const r = t.record;
  const { data: mp, problem } = useLoad<MpProfile>(() => getProfile(id), id);
  if (problem) return <Frame><p role="alert" className="text-red-700">{problem === "missing" ? r.noSuchMp : r.failed}</p></Frame>;
  if (!mp) return <Frame><p className="text-gray-500">{r.loading}</p></Frame>;
  const f = mp.figures;
  return (
    <Frame>
      <section className="space-y-1">
        <div className="flex items-center gap-4">
          <MpPortrait id={id} name={mp.name} large />
          <div>
            <h1 className="text-xl font-semibold">{mp.name}</h1>
            <p className="text-gray-700">{mp.fraction_name ?? mp.fraction ?? r.noFraction}</p>
          </div>
        </div>
        <p className="text-sm text-gray-500">
          {[
            mp.nominated_by && `${r.nominatedBy}: ${mp.nominated_by}`,
            mp.elected_via === "constituency"
              ? `${r.electedConstituency}${mp.constituency ? ` (${mp.constituency})` : ""}`
              : mp.elected_via === "list"
                ? r.electedList
                : null,
            mp.terms_served && `${r.terms}: ${mp.terms_served}`,
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
        <External href={mp.source_url}>{r.officialMp}</External>
      </section>

      <section className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-lg border border-gray-200 p-3">
          <p className="text-sm text-gray-500">{r.withFraction}</p>
          <p className="text-2xl font-semibold tabular-nums">{percent(f.with_fraction, t)}</p>
          <p className="text-xs text-gray-500">{r.ofVotes(f.same, f.compared)}</p>
        </div>
        <div className="rounded-lg border border-gray-200 p-3">
          <p className="text-sm text-gray-500">{r.participation}</p>
          <p className="text-2xl font-semibold tabular-nums">{percent(f.participation, t)}</p>
          <p className="text-xs text-gray-500">{r.ofVotes(f.voted, f.listed)}</p>
        </div>
        <p className="text-xs text-gray-500 sm:col-span-2">{f.method[lang]}</p>
      </section>

      {mp.fractions.length > 0 && (
        <Section title={r.eachFraction}>
          <ul className="space-y-1 text-sm">
            {mp.fractions.map((row) => (
              <li key={row.fraction} className="grid grid-cols-[1fr_auto] items-center gap-x-3">
                <span>
                  {row.fraction_name ?? row.fraction}
                  <span className="mt-0.5 block h-2 rounded-full bg-gray-100">
                    <span className="block h-2 rounded-full bg-blue-700" style={{ width: `${row.share * 100}%` }} />
                  </span>
                </span>
                <span className="tabular-nums text-gray-700">
                  {percent(row.share, t)} <span className="text-xs text-gray-500">({r.ofVotes(row.same, row.compared)})</span>
                </span>
              </li>
            ))}
          </ul>
          <p className="text-xs text-gray-500">{mp.fractions_method[lang]}</p>
        </Section>
      )}

      <Section title={r.recentVotes}>
        <div className="overflow-x-auto rounded-lg border border-gray-200">
          <table className="w-full text-sm" aria-label={r.recentVotes}>
            <thead className="bg-gray-50 text-left text-gray-600">
              <tr>
                <th className="px-2 py-1 font-medium">{t.results.time}</th>
                <th className="px-2 py-1 font-medium">{t.results.subject}</th>
                <th className="px-2 py-1 font-medium">{t.results.choice}</th>
                <th className="px-2 py-1 font-medium">{t.results.result}</th>
              </tr>
            </thead>
            <tbody>
              {mp.votes.map((v) => (
                <tr key={v.vote_id} className="border-t border-gray-100 align-top">
                  <td className="whitespace-nowrap px-2 py-1">{v.voted_at}</td>
                  <td className="px-2 py-1">
                    <a href={`?v=${v.vote_id}`} className={link}>
                      {v.subject ?? r.noSubject}
                    </a>
                    {v.stage && <span className="text-gray-500"> · {v.stage}</span>}
                  </td>
                  <td className="px-2 py-1">
                    <span className="inline-flex items-center gap-1">
                      <span className="h-2 w-2 rounded-full" style={{ background: CHOICE_COLORS[v.choice] }} />
                      {t.choices[v.choice] ?? v.choice}
                    </span>
                  </td>
                  <td className="px-2 py-1">{v.result}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      <Section title={r.recentSpeeches}>
        <Speeches items={mp.speeches} empty={r.noSpeeches} />
        <p className="text-xs text-gray-500">{r.chairNote}</p>
      </Section>

      <Section title={r.recentInterviews}>
        <Speeches items={mp.interviews} empty={r.noInterviews} />
      </Section>

      {mp.positions.length > 0 && (
        <Section title={r.positions}>
          <ul className="list-disc space-y-1 pl-5 text-sm text-gray-700">
            {mp.positions.map((p, i) => (
              <li key={i}>
                {p.body}: {p.role.toLowerCase()} ({p.date_from})
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title={r.findings}>
        {mp.findings.length ? (
          <ul className="space-y-1 text-sm">
            {mp.findings.map((d, i) => (
              <li key={i}>
                <span className="text-gray-500">{d.doc_date} · {t.docTypes[d.doc_type] ?? d.doc_type}:</span>{" "}
                <External href={d.source_url}>{d.title}</External>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-gray-500">{r.noFindings}</p>
        )}
      </Section>
    </Frame>
  );
}
