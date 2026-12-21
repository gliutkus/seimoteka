// What each tool returned, as the Streamlit app showed it: vote tables with a
// link to each vote, the figures for agreement and cohesion with their
// definitions, and passages with how retrieval ranked them. The data is the
// tool's own (`artifact`), the same rows the model read.
import { type ReactNode, useEffect, useState } from "react";
import { getRoster } from "./api/client";
import { speakerOf } from "./citations";
import { useLang } from "./i18n";
import type { Labels } from "./labels";
import { MpName } from "./mp";

type Row = Record<string, unknown>;

interface Vote extends Row {
  vote_id?: number;
  voted_at: string;
  subject: string | null;
  stage: string | null;
  kind?: string;
  formulation?: string | null;
  formulation_a?: string | null;
  formulation_b?: string | null;
  result: string | null;
  source: string;
}

export interface Passage extends Row {
  doc_type: string;
  title: string;
  doc_date: string | null;
  speaker_name: string | null;
  section: string | null;
  source_url: string;
  content: string;
  found_by?: number[];
  lexical_rank: number | null;
  dense_rank: number | null;
  score: number;
}

// Only web links become links: a source is the record's URL, never a script.
export function SourceLink({ href, children }: { href: unknown; children: ReactNode }) {
  if (typeof href !== "string" || !/^https?:\/\//.test(href)) return null;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="text-blue-700 underline">
      {children}
    </a>
  );
}

const text = (value: unknown) => (value === null || value === undefined ? "" : String(value));
// "2026-03-12T10:41:00+02:00" → "2026-03-12 10:41"; a day stays a day.
const when = (value: unknown) => text(value).slice(0, 16).replace("T", " ");

interface Column<T> {
  header: string;
  cell: (row: T) => ReactNode;
  number?: boolean;
}

function Table<T>({ rows, columns, label }: { rows: T[]; columns: Column<T>[]; label: string }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-gray-200">
      <table className="w-full border-collapse text-xs [overflow-wrap:normal]" aria-label={label}>
        <thead className="bg-gray-50 text-left text-gray-600">
          <tr>
            {columns.map((c) => (
              <th key={c.header} scope="col" className={`whitespace-nowrap px-2 py-2 font-medium ${c.number ? "text-right" : ""}`}>
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i} className="border-t border-gray-100 align-top">
              {columns.map((c) => (
                <td key={c.header} className={`px-2 py-1 ${c.number ? "text-right tabular-nums whitespace-nowrap" : ""}`}>
                  {c.cell(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function motion(vote: Vote): string {
  if (vote.kind === "alternative") return `A: ${text(vote.formulation_a)} / B: ${text(vote.formulation_b)}`;
  return text(vote.formulation);
}

const voteLink = (R: Labels["results"]): Column<Vote> => ({
  header: R.source,
  cell: (v) => <SourceLink href={v.source}>{R.vote}</SourceLink>,
});
const voteStart = (R: Labels["results"]): Column<Vote>[] => [
  { header: R.time, cell: (v) => when(v.voted_at) },
  {
    header: R.subject,
    // The vote's own page, with every member's choice.
    cell: (v) =>
      typeof v.vote_id === "number" ? (
        <a href={`?v=${v.vote_id}`} className="text-blue-700 underline">
          {text(v.subject)}
        </a>
      ) : (
        text(v.subject)
      ),
  },
  { header: R.stage, cell: (v) => text(v.stage) },
];
const count = (key: string): ((v: Vote) => string) => (v) => text(v[key]);

const foundBy = (R: Labels["results"], indices: number[] = [0]) =>
  indices.map((i) => (i === 0 ? R.byQuery : `${i} ${R.byRewrite}`)).join(", ");

export function Passages({ passages }: { passages: Passage[] }) {
  const { t } = useLang();
  const R = t.results;
  return (
    <div className="space-y-2">
      <Table
        label={R.passages}
        rows={passages}
        columns={[
          { header: R.docType, cell: (p) => t.docTypes[p.doc_type] ?? p.doc_type },
          { header: R.title, cell: (p) => <span className="block min-w-36">{p.title}</span> },
          { header: R.date, cell: (p) => <time className="whitespace-nowrap">{text(p.doc_date)}</time> },
          { header: R.speaker, cell: (p) => <span className="whitespace-nowrap">{text(speakerOf(p, t))}</span> },
          { header: R.foundBy, cell: (p) => <span className="block min-w-28">{foundBy(R, p.found_by)}</span> },
          { header: R.bm25, cell: (p) => text(p.lexical_rank), number: true },
          { header: R.dense, cell: (p) => text(p.dense_rank), number: true },
          { header: R.rrf, cell: (p) => (typeof p.score === "number" ? p.score.toFixed(4) : ""), number: true },
          { header: R.source, cell: (p) => <SourceLink href={p.source_url}>{R.open}</SourceLink> },
        ]}
      />
      {passages.map((p, i) => (
        <details key={i} className="rounded-lg border border-gray-100 px-2 py-1">
          <summary className="cursor-pointer text-xs text-gray-700">
            {p.title} · {speakerOf(p, t) || p.section || ""}
          </summary>
          <p className="mt-1 whitespace-pre-wrap text-xs text-gray-800">{p.content}</p>
        </details>
      ))}
    </div>
  );
}

function Note({ children }: { children: ReactNode }) {
  return <p className="text-xs text-gray-500">{children}</p>;
}

function Votes({ votes, columns }: { votes: Vote[]; columns: Column<Vote>[] }) {
  const { t } = useLang();
  return votes.length ? <Table label={t.results.votes} rows={votes} columns={columns} /> : null;
}

export function ToolResultView({ name, data }: { name: string; data: Row }) {
  const { t, lang } = useLang();
  const R = t.results;
  const votes = (data.votes as Vote[] | undefined) ?? [];
  // A turn saved before the tools counted has no total.
  const found = Math.max(Number(data.found ?? 0), votes.length);
  const outside = data.outside_dates as string[] | undefined;
  return (
    <div className="space-y-2">
      {outside?.length ? <Note>{R.outsideDates + outside.join(", ")}</Note> : null}
      {name === "voting_record" && (
        <>
          <p>
            <strong>
              <Named name={text(data.mp)} />
            </strong>
            : {R.votesFound} {found}
            {found > votes.length && `; ${R.newestShown} ${votes.length}`}
          </p>
          <Votes
            votes={votes}
            columns={[
              ...voteStart(R),
              { header: R.motion, cell: motion },
              { header: R.choice, cell: (v) => t.choices[text(v.choice)] ?? text(v.choice) },
              { header: R.fractionThen, cell: count("fraction_then") },
              { header: R.result, cell: count("result") },
              voteLink(R),
            ]}
          />
        </>
      )}
      {name === "find_votes" && (
        <>
          <p>
            {R.votesFoundCap} {found}
            {found > votes.length && `; ${R.newestShown} ${votes.length}`}
          </p>
          <Votes
            votes={votes}
            columns={[
              ...voteStart(R),
              { header: R.motion, cell: motion },
              { header: R.forA, cell: count("total_for"), number: true },
              { header: R.againstB, cell: count("total_against"), number: true },
              { header: R.abstained, cell: count("total_abstain"), number: true },
              { header: R.result, cell: count("result") },
              voteLink(R),
            ]}
          />
        </>
      )}
      {name === "voting_agreement" && (
        <>
          <Table
            label={R.agreement}
            rows={[data]}
            columns={[
              { header: R.mp, cell: (d) => <Named name={text(d.mp_a)} /> },
              { header: R.otherMp, cell: (d) => <Named name={text(d.mp_b)} /> },
              { header: R.bothVoted, cell: (d) => text(d.both_voted), number: true },
              { header: R.same, cell: (d) => text(d.same_choice), number: true },
              { header: R.different, cell: (d) => text(d.different_choice), number: true },
              { header: R.onlyOne, cell: (d) => text(d.only_one_voted), number: true },
              { header: R.agreementShare, cell: (d) => text(d.agreement), number: true },
            ]}
          />
          <Period data={data} />
          <Note>{text(data.method)}</Note>
        </>
      )}
      {name === "fraction_cohesion" && (
        <>
          <Table
            label={R.cohesion}
            rows={[data]}
            columns={[
              { header: R.fraction, cell: (d) => text(d.fraction_name || d.fraction) },
              { header: R.votesCounted, cell: (d) => text(d.votes_with_two_or_more_voting), number: true },
              { header: R.cohesionShare, cell: (d) => text(d.cohesion), number: true },
              { header: R.unanimous, cell: (d) => text(d.unanimous), number: true },
              { header: R.participation, cell: (d) => text(d.participation), number: true },
            ]}
          />
          <Period data={data} />
          <Note>{text((lang === "lt" && data.method_lt) || data.method)}</Note>
        </>
      )}
      {name === "programme_votes" && <ProgrammeVotes data={data} votes={votes} />}
      {name === "search_documents" && <Search data={data} />}
    </div>
  );
}

function Period({ data }: { data: Row }) {
  const R = useLang().t.results;
  const period = data.period as { since?: string; until?: string } | undefined;
  if (!period) return null;
  const since = period.since === "start of the term" ? R.termStart : text(period.since);
  const until = period.until === "latest vote in the record" ? R.latestVote : text(period.until);
  return (
    <Note>
      {R.period}: {since} – {until}
    </Note>
  );
}

function ProgrammeVotes({ data, votes }: { data: Row; votes: Vote[] }) {
  const R = useLang().t.results;
  const passages = (data.passages as Passage[] | undefined) ?? [];
  const found = typeof data.found === "number" ? data.found : votes.length;
  return (
    <>
      <p>
        <strong>{text(data.party)}</strong>: {R.nominated} {text(data.mps_nominated)}
      </p>
      {passages.length > 0 && <Passages passages={passages} />}
      <p>
        {R.votesFoundCap} {found}
        {found > votes.length && `; ${R.newestShown} ${votes.length}`}
      </p>
      <Votes
        votes={votes}
        columns={[
          ...voteStart(R),
          { header: R.listed, cell: count("listed"), number: true },
          { header: R.for, cell: count("uz"), number: true },
          { header: R.against, cell: count("pries"), number: true },
          { header: R.abstained, cell: count("susilaike"), number: true },
          { header: R.forA2, cell: count("a"), number: true },
          { header: R.forB, cell: count("b"), number: true },
          { header: R.didNotVote, cell: count("nebalsavo"), number: true },
          { header: R.result, cell: count("result") },
          voteLink(R),
        ]}
      />
      <Note>{text(data.method)}</Note>
    </>
  );
}

function Search({ data }: { data: Row }) {
  const R = useLang().t.results;
  const queries = (data.queries as string[] | undefined) ?? [];
  const passages = (data.passages as Passage[] | undefined) ?? [];
  return (
    <>
      {queries.length > 1 && (
        <div className="text-xs text-gray-600">
          <p>{R.alsoSearched}</p>
          <ol className="ml-5 list-decimal">
            {queries.slice(1).map((q, i) => (
              <li key={i}>{q}</li>
            ))}
          </ol>
        </div>
      )}
      {passages.length ? (
        <>
          <Passages passages={passages} />
          <Note>{R.rankingNote}</Note>
        </>
      ) : (
        <p>{R.noPassages}</p>
      )}
    </>
  );
}

// A name the tools returned, linked to the MP's card when it is exactly the
// full name of a current MP; otherwise the name as written.
const EMPTY_ROSTER = new Map<string, number>();
let cachedRoster: Map<string, number> | null = null;
let rosterPromise: Promise<Map<string, number>> | null = null;

function loadRosterMap(): Promise<Map<string, number>> {
  if (cachedRoster) return Promise.resolve(cachedRoster);
  if (!rosterPromise) {
    rosterPromise = getRoster()
      .then((all) => {
        cachedRoster = new Map(all.map((m) => [m.name, m.mp_id]));
        return cachedRoster;
      })
      .catch(() => {
        rosterPromise = null;
        return EMPTY_ROSTER;
      });
  }
  return rosterPromise;
}

function useRoster(): Map<string, number> {
  const [names, setNames] = useState<Map<string, number>>(() => cachedRoster ?? EMPTY_ROSTER);
  useEffect(() => {
    if (cachedRoster) return;
    let active = true;
    void loadRosterMap().then((map) => {
      if (active && map.size) setNames(map);
    });
    return () => {
      active = false;
    };
  }, []);
  return names;
}

function Named({ name }: { name: string }) {
  const id = useRoster().get(name);
  return id ? <MpName id={id} name={name} /> : <>{name}</>;
}
