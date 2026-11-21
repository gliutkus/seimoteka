// What each tool returned, as the Streamlit app showed it: vote tables with a
// link to each vote, the figures for agreement and cohesion with their
// definitions, and passages with how retrieval ranked them. The data is the
// tool's own (`artifact`), the same rows the model read.
import type { ReactNode } from "react";
import { CHOICES, DOC_TYPES, RESULTS } from "./labels";

type Row = Record<string, unknown>;

interface Vote extends Row {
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
      <table className="w-full border-collapse text-xs" aria-label={label}>
        <thead className="bg-gray-50 text-left text-gray-600">
          <tr>
            {columns.map((c) => (
              <th key={c.header} scope="col" className={`px-2 py-1 font-medium ${c.number ? "text-right" : ""}`}>
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i} className="border-t border-gray-100 align-top">
              {columns.map((c) => (
                <td key={c.header} className={`px-2 py-1 ${c.number ? "text-right tabular-nums" : ""}`}>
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

const voteLink: Column<Vote> = {
  header: RESULTS.source,
  cell: (v) => <SourceLink href={v.source}>{RESULTS.vote}</SourceLink>,
};
const voteStart: Column<Vote>[] = [
  { header: RESULTS.time, cell: (v) => when(v.voted_at) },
  { header: RESULTS.subject, cell: (v) => text(v.subject) },
  { header: RESULTS.stage, cell: (v) => text(v.stage) },
];
const count = (key: string): ((v: Vote) => string) => (v) => text(v[key]);

const foundBy = (indices: number[] = [0]) =>
  indices.map((i) => (i === 0 ? RESULTS.byQuery : `${i} ${RESULTS.byRewrite}`)).join(", ");

export function Passages({ passages }: { passages: Passage[] }) {
  return (
    <div className="space-y-2">
      <Table
        label={RESULTS.passages}
        rows={passages}
        columns={[
          { header: RESULTS.docType, cell: (p) => DOC_TYPES[p.doc_type] ?? p.doc_type },
          { header: RESULTS.title, cell: (p) => p.title },
          { header: RESULTS.date, cell: (p) => text(p.doc_date) },
          { header: RESULTS.speaker, cell: (p) => text(p.speaker_name) },
          { header: RESULTS.foundBy, cell: (p) => foundBy(p.found_by) },
          { header: RESULTS.bm25, cell: (p) => text(p.lexical_rank), number: true },
          { header: RESULTS.dense, cell: (p) => text(p.dense_rank), number: true },
          { header: RESULTS.rrf, cell: (p) => (typeof p.score === "number" ? p.score.toFixed(4) : ""), number: true },
          { header: RESULTS.source, cell: (p) => <SourceLink href={p.source_url}>{RESULTS.open}</SourceLink> },
        ]}
      />
      {passages.map((p, i) => (
        <details key={i} className="rounded-lg border border-gray-100 px-2 py-1">
          <summary className="cursor-pointer text-xs text-gray-700">
            {p.title} · {p.speaker_name || p.section || ""}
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
  return votes.length ? <Table label={RESULTS.votes} rows={votes} columns={columns} /> : null;
}

export function ToolResultView({ name, data }: { name: string; data: Row }) {
  const votes = (data.votes as Vote[] | undefined) ?? [];
  const outside = data.outside_dates as string[] | undefined;
  return (
    <div className="space-y-2">
      {outside?.length ? <Note>{RESULTS.outsideDates + outside.join(", ")}</Note> : null}
      {name === "voting_record" && (
        <>
          <p>
            <strong>{text(data.mp)}</strong>: {RESULTS.votesFound} {votes.length}
          </p>
          <Votes
            votes={votes}
            columns={[
              ...voteStart,
              { header: RESULTS.motion, cell: motion },
              { header: RESULTS.choice, cell: (v) => CHOICES[text(v.choice)] ?? text(v.choice) },
              { header: RESULTS.fractionThen, cell: count("fraction_then") },
              { header: RESULTS.result, cell: count("result") },
              voteLink,
            ]}
          />
        </>
      )}
      {name === "find_votes" && (
        <>
          <p>
            {RESULTS.votesFoundCap} {votes.length}
          </p>
          <Votes
            votes={votes}
            columns={[
              ...voteStart,
              { header: RESULTS.motion, cell: motion },
              { header: RESULTS.forA, cell: count("total_for"), number: true },
              { header: RESULTS.againstB, cell: count("total_against"), number: true },
              { header: RESULTS.abstained, cell: count("total_abstain"), number: true },
              { header: RESULTS.result, cell: count("result") },
              voteLink,
            ]}
          />
        </>
      )}
      {name === "voting_agreement" && (
        <>
          <Table
            label={RESULTS.agreement}
            rows={[data]}
            columns={[
              { header: RESULTS.mp, cell: (d) => text(d.mp_a) },
              { header: RESULTS.otherMp, cell: (d) => text(d.mp_b) },
              { header: RESULTS.bothVoted, cell: (d) => text(d.both_voted), number: true },
              { header: RESULTS.same, cell: (d) => text(d.same_choice), number: true },
              { header: RESULTS.different, cell: (d) => text(d.different_choice), number: true },
              { header: RESULTS.onlyOne, cell: (d) => text(d.only_one_voted), number: true },
              { header: RESULTS.agreementShare, cell: (d) => text(d.agreement), number: true },
            ]}
          />
          <Period data={data} />
          <Note>{text(data.method)}</Note>
        </>
      )}
      {name === "fraction_cohesion" && (
        <>
          <Table
            label={RESULTS.cohesion}
            rows={[data]}
            columns={[
              { header: RESULTS.fraction, cell: (d) => text(d.fraction_name || d.fraction) },
              { header: RESULTS.votesCounted, cell: (d) => text(d.votes_with_two_or_more_voting), number: true },
              { header: RESULTS.cohesionShare, cell: (d) => text(d.cohesion), number: true },
              { header: RESULTS.unanimous, cell: (d) => text(d.unanimous), number: true },
              { header: RESULTS.participation, cell: (d) => text(d.participation), number: true },
            ]}
          />
          <Period data={data} />
          <Note>{text(data.method_lt || data.method)}</Note>
        </>
      )}
      {name === "programme_votes" && <ProgrammeVotes data={data} votes={votes} />}
      {name === "search_documents" && <Search data={data} />}
    </div>
  );
}

function Period({ data }: { data: Row }) {
  const period = data.period as { since?: string; until?: string } | undefined;
  if (!period) return null;
  const since = period.since === "start of the term" ? RESULTS.termStart : text(period.since);
  const until = period.until === "latest vote in the record" ? RESULTS.latestVote : text(period.until);
  return (
    <Note>
      {RESULTS.period}: {since} – {until}
    </Note>
  );
}

function ProgrammeVotes({ data, votes }: { data: Row; votes: Vote[] }) {
  const passages = (data.passages as Passage[] | undefined) ?? [];
  const found = typeof data.found === "number" ? data.found : votes.length;
  return (
    <>
      <p>
        <strong>{text(data.party)}</strong>: {RESULTS.nominated} {text(data.mps_nominated)}
      </p>
      {passages.length > 0 && <Passages passages={passages} />}
      <p>
        {RESULTS.votesFoundCap} {found}
        {found > votes.length && `; ${RESULTS.newestShown} ${votes.length}`}
      </p>
      <Votes
        votes={votes}
        columns={[
          ...voteStart,
          { header: RESULTS.listed, cell: count("listed"), number: true },
          { header: RESULTS.for, cell: count("uz"), number: true },
          { header: RESULTS.against, cell: count("pries"), number: true },
          { header: RESULTS.abstained, cell: count("susilaike"), number: true },
          { header: RESULTS.forA2, cell: count("a"), number: true },
          { header: RESULTS.forB, cell: count("b"), number: true },
          { header: RESULTS.didNotVote, cell: count("nebalsavo"), number: true },
          { header: RESULTS.result, cell: count("result") },
          voteLink,
        ]}
      />
      <Note>{text(data.method)}</Note>
    </>
  );
}

function Search({ data }: { data: Row }) {
  const queries = (data.queries as string[] | undefined) ?? [];
  const passages = (data.passages as Passage[] | undefined) ?? [];
  return (
    <>
      {queries.length > 1 && (
        <div className="text-xs text-gray-600">
          <p>{RESULTS.alsoSearched}</p>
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
          <Note>{RESULTS.rankingNote}</Note>
        </>
      ) : (
        <p>{RESULTS.noPassages}</p>
      )}
    </>
  );
}
