// A vote's own page (?v=<id>) and an MP's profile (?mp=<id>): the record, laid
// out for people, with every figure's definition and a link to the Seimas
// page it comes from.
import { type ReactNode, useEffect, useState } from "react";
import { ApiError, getProfile, getVote, type MpProfile, type Speech, type VoteView } from "./api/client";
import { MpPortrait } from "./MpPortrait";
import { Explanation } from "./Explanation";
import { Hemicycle } from "./Hemicycle";
import SiteHeader from "./SiteHeader";
import { useLang } from "./i18n";
import { CHOICE_COLORS, MpName, percent } from "./mp";

// Factions in the 2024–2028 vote feed and their 2024 programme list IDs.
// A faction can represent multiple parties. Mixed and unaffiliated rows have no profile.
const factionProfiles = new Map<string, number>([
  ["LSDPF", 3], ["TS-LKDF", 13], ["NAF", 12], ["DFVL", 11], ["LSF", 14],
]);

function FactionProfile({ code }: { code: string | null }) {
  const { t } = useLang();
  if (code === "LVŽ-KŠSF") {
    return (
      <div>
        {code}
        <div className="flex flex-wrap gap-x-3 text-xs font-medium">
          <a className="faction-profile" href="?list=8">LVŽS</a>
          <a className="faction-profile" href="?list=17">LLRA-KŠS</a>
        </div>
      </div>
    );
  }
  const id = code && factionProfiles.get(code);
  return id ? <a className="faction-profile" href={`?list=${id}`}>{code}</a> : <>{code ?? t.record.noFraction}</>;
}

function Frame({ children }: { children: ReactNode }) {
  const { t } = useLang();
  return (
    <div className="record-shell mx-auto max-w-3xl space-y-6 px-4 pb-12">
      <SiteHeader>
        <a href="?chat=1">
          {t.text.askYourOwn}
        </a>
      </SiteHeader>
      <main className="space-y-6">{children}</main>
    </div>
  );
}

function useLoad<T>(load: () => Promise<T>, key: number) {
  const [data, setData] = useState<T | null>(null);
  const [problem, setProblem] = useState<"missing" | "failed" | null>(null);
  useEffect(() => {
    load().then(setData, (error) =>
      setProblem(error instanceof ApiError && error.status === 404 ? "missing" : "failed"),
    );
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
  const { t, lang } = useLang();
  const lt = lang === "lt";
  const alt = vote.kind === "alternative";
  const parts: [string, number][] = [
    [alt ? "a" : "uz", vote.total_for],
    [alt ? "b" : "pries", vote.total_against],
    ["susilaike", vote.total_abstain],
  ];
  const sum = parts.reduce((total, [, n]) => total + n, 0);
  const mismatch =
    parts.some(([key, n]) => vote.members.filter((m) => m.choice === key).length !== n) ||
    (vote.total_voted != null && vote.total_voted !== sum);
  return (
    <section className="flex flex-col justify-center rounded-3xl bg-[#143e35] p-6 text-white sm:p-8">
      <div className="flex items-center justify-between gap-2 text-sm text-[#bee6d8]">
        <h2>{lt ? "Balsavimo rezultatas" : "Vote result"}</h2>
        <span className="tabular-nums">
          {lt ? "Balsavo" : "Voted"} · {vote.total_voted ?? sum}
        </span>
      </div>
      <p className="my-5 text-balance text-3xl font-semibold tracking-tight first-letter:uppercase">{vote.result || "–"}</p>
      <div className="mb-3 flex h-3 gap-px overflow-hidden rounded-full bg-white/10" aria-hidden="true">
        {parts
          .filter(([, n]) => n > 0)
          .map(([key, n]) => (
            <div key={key} style={{ flex: n, background: CHOICE_COLORS[key] }} />
          ))}
      </div>
      <dl className="divide-y divide-white/15">
        {parts.map(([key, n]) => (
          <div key={key} className="flex items-center justify-between gap-3 py-2.5">
            <dt className="flex items-center gap-2 text-sm">
              <span
                className="size-2.5 shrink-0 rounded-full ring-1 ring-white/30"
                style={{ background: CHOICE_COLORS[key] }}
              />
              <span className="first-letter:uppercase">{t.choices[key]}</span>
            </dt>
            <dd className="flex items-baseline gap-2 tabular-nums">
              <strong className="text-xl">{n}</strong>
              <span className="w-16 text-right text-sm text-[#cae9dd]">{percent(sum ? n / sum : null, t)}</span>
            </dd>
          </div>
        ))}
      </dl>
      <p className="mt-2 text-xs leading-relaxed text-[#cae9dd]">
        {lt
          ? `Procentai nuo visų atiduotų balsų, įskaitant susilaikiusius (${sum}).`
          : `Shares of all votes cast, including abstentions (${sum}).`}
      </p>
      {mismatch && (
        <p className="mt-3 rounded-lg bg-white/10 p-3 text-sm">
          {lt
            ? "Duomenys nesutampa. Čia pateikti skelbti rezultatai, o diagramoje ir lentelėje – individualūs įrašai."
            : "The counts differ. This summary uses published totals. The diagram and table use individual records."}
        </p>
      )}
    </section>
  );
}

export function VotePage({ id }: { id: number }) {
  const { t, lang } = useLang();
  const lt = lang === "lt";
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("");
  const r = t.record;
  const { data: vote, problem } = useLoad(() => getVote(id), id);
  const [view, setView] = useState<"fraction" | "member">("fraction");
  if (problem)
    return (
      <Frame>
        <p role="alert" className="text-red-700">
          {problem === "missing" ? r.noSuchVote : r.failed}
        </p>
      </Frame>
    );
  if (!vote)
    return (
      <Frame>
        <p className="text-gray-500">{r.loading}</p>
      </Frame>
    );
  const choices = ["uz", "a", "susilaike", "b", "pries", "nebalsavo"].filter((c) =>
    vote.fractions.some((f) => f.choices[c]),
  );
  const fold = (text: string) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  const shortTitle = vote.subject?.match(/^Seimo nutarimo „(Dėl .+)“ projektas \(Nr\. [^)]+\)?\); priėmimas$/)?.[1];
  const search = fold(query.trim());
  const members = vote.members.filter(
    (m) => (!filter || m.choice === filter) && fold(m.name + " " + (m.fraction ?? "")).includes(search),
  );
  return (
    <div className="vote-page min-h-screen bg-[#f3f5ef] text-[#142e29]">
      <div className="mx-auto max-w-[1200px] px-4 pb-14 sm:px-8">
        <SiteHeader>
          <a href="?chat=1">
            {t.text.askYourOwn}
          </a>
        </SiteHeader>
        <main>
          <section className="vote-intro">
            <div className="vote-meta">
              <span>{vote.kind === "alternative" ? (lt ? "Alternatyvus balsavimas · A / B" : "Alternative vote · A / B") : r.vote}</span>
              <time>{vote.voted_at}</time>
              {vote.stage && <span>{vote.stage}</span>}
              {vote.bill_number && <span>{vote.bill_number}</span>}
            </div>
            <h1>{shortTitle ?? vote.subject ?? r.noSubject}</h1>
            {vote.kind === "alternative" && (
              <div className="vote-options">
                {[vote.formulation_a, vote.formulation_b].map((option, i) => (
                  <p key={i}><b style={{ background: CHOICE_COLORS[i ? "b" : "a"] }}>{i ? "B" : "A"}</b>{option || "–"}</p>
                ))}
              </div>
            )}
            <div className="vote-links">
              {(shortTitle || (vote.kind !== "alternative" && vote.formulation)) && (
                <details>
                  <summary>{lt ? "Oficiali formuluotė" : "Official wording"}</summary>
                  {shortTitle && <p>{vote.subject}</p>}
                  {vote.formulation && <p>{vote.formulation}</p>}
                </details>
              )}
              <External href={vote.source}>{r.official}</External>
            </div>
            {vote.record_source === "portal" && (
              <p role="note" className="text-sm text-gray-600">
                {r.portalNote}
              </p>
            )}
          </section>
          <div className="grid gap-5 lg:grid-cols-[minmax(345px,1fr)_2fr]">
            <TallyBar vote={vote} />
            <Hemicycle vote={vote} />
          </div>
          <p className="my-4 text-xs leading-relaxed text-[#50665e]">
            {r.layoutNote} {r.notVotedNote}
          </p>
          {vote.explanation && <Explanation written={vote.explanation} alternative={vote.kind === "alternative"} />}
          <div className="mt-10 border-t border-[#cedbd5] pt-7 mb-5 flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-2xl font-semibold tracking-tight">{lt ? "Balsų pasiskirstymas" : "Vote breakdown"}</h2>
            <div
              className="flex rounded-xl border border-[#d6e0d9] bg-white p-1 text-sm"
              role="tablist"
              onKeyDown={(e) => {
                if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
                  e.preventDefault();
                  const next = view === "fraction" ? "member" : "fraction";
                  setView(next);
                  const target = e.currentTarget.querySelector<HTMLButtonElement>(`[data-tab="${next}"]`);
                  target?.focus();
                }
              }}
            >
              {(["fraction", "member"] as const).map((v) => (
                <button
                  key={v}
                  type="button"
                  role="tab"
                  data-tab={v}
                  tabIndex={view === v ? 0 : -1}
                  aria-selected={view === v}
                  onClick={() => setView(v)}
                  className={`rounded-lg px-3 py-2 ${view === v ? "bg-[#00765c] text-white" : "text-[#45645c]"}`}
                >
                  {v === "fraction" ? r.byFraction : r.byMember}
                </button>
              ))}
            </div>
          </div>
          {view === "member" && (
            <div className="mb-3 flex flex-wrap gap-2">
              <input
                type="search"
                className="min-w-0 flex-auto rounded-xl border border-[#d6e0d9] bg-white px-4 py-2"
                placeholder={lt ? "Ieškoti pagal pavardę ar frakciją" : "Search by name or group"}
                aria-label={lt ? "Seimo narių paieška" : "Search MPs"}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              <select
                className="max-w-full rounded-xl border border-[#d6e0d9] bg-white px-4 py-2"
                aria-label={t.results.choice}
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              >
                <option value="">{lt ? "Visi pasirinkimai" : "All choices"}</option>
                {choices.map((c) => (
                  <option key={c} value={c}>
                    {t.choices[c]}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="vote-table overflow-x-auto rounded-2xl border border-[#d6e0d9] bg-white">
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
                      <td className="px-2 py-1">
                        <div className="font-bold"><FactionProfile code={f.fraction} /></div>
                        <div aria-hidden="true" className="mt-1 flex h-1.5 w-20 overflow-hidden rounded-full sm:w-36">
                          {choices.map((c) => (
                            <span key={c} style={{ flex: f.choices[c] ?? 0, background: CHOICE_COLORS[c] }} />
                          ))}
                        </div>
                      </td>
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
                  {!members.length && (
                    <tr>
                      <td colSpan={3}>{lt ? "Narių nerasta" : "No matching MPs"}</td>
                    </tr>
                  )}
                  {members.map((m) => (
                    <tr key={m.mp_id} className="border-t border-gray-100">
                      <td className="px-2 py-1">
                        <MpName id={m.mp_id} name={m.name} />
                      </td>
                      <td className="px-2 py-1"><FactionProfile code={m.fraction} /></td>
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
        </main>
      </div>
    </div>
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

/** The interview's page at the quoted moment, from its link to YouTube. */
function transcriptUrl(source: string): string | undefined {
  try {
    const parsed = new URL(source);
    const id = parsed.searchParams.get("v") || (parsed.hostname === "youtu.be" ? parsed.pathname.slice(1) : null);
    if (!id || !/^[\w-]{11}$/.test(id)) return undefined;
    const t = parseInt(parsed.searchParams.get("t") ?? "0", 10);
    return `?interview=${encodeURIComponent(id)}#t${Number.isFinite(t) && t >= 0 ? t : 0}`;
  } catch {
    return undefined;
  }
}

function Speeches({ items, empty, transcript }: { items: Speech[]; empty: string; transcript?: string }) {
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
          {transcript && s.source && (
            <a className={link} href={transcriptUrl(s.source)}>
              {transcript}
            </a>
          )}
        </li>
      ))}
    </ul>
  );
}

export function MpPage({ id }: { id: number }) {
  const { t, lang } = useLang();
  const r = t.record;
  const { data: mp, problem } = useLoad<MpProfile>(() => getProfile(id), id);
  if (problem)
    return (
      <Frame>
        <p role="alert" className="text-red-700">
          {problem === "missing" ? r.noSuchMp : r.failed}
        </p>
      </Frame>
    );
  if (!mp)
    return (
      <Frame>
        <p className="text-gray-500">{r.loading}</p>
      </Frame>
    );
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
                  {percent(row.share, t)}{" "}
                  <span className="text-xs text-gray-500">({r.ofVotes(row.same, row.compared)})</span>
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
        <Speeches
          items={mp.interviews}
          empty={r.noInterviews}
          transcript={lang === "lt" ? "Skaityti visą nuorašą" : "Read the whole transcript"}
        />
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
                <span className="text-gray-500">
                  {d.doc_date} · {t.docTypes[d.doc_type] ?? d.doc_type}:
                </span>{" "}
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
