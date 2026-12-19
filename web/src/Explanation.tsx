// "Ką reiškia šis balsavimas?" on a vote's page: the stored explanation
// (rag/explain.py). Every claim opens to the passage it rests on, every argument
// carries its speaker, and what could not be found is listed, not left out.
import type { ReactNode } from "react";
import type { VoteExplanation } from "./api/client";
import { useLang } from "./i18n";
import { MpName } from "./mp";

type Claim = VoteExplanation["summary"];
type Source = VoteExplanation["sources"][number];

function Quotes({ claim, sources }: { claim: Claim; sources: Source[] }) {
  const { t } = useLang();
  return (
    <details className="mt-1 text-sm">
      <summary className="w-fit cursor-pointer py-1 text-[#00765c] underline-offset-3 hover:underline">
        {t.explanation.source}
      </summary>
      <ul className="mt-1 space-y-3 border-l-2 border-[#cfe0d7] pl-3 text-[#45645c]">
        {claim.quotes.map((quote, i) => {
          const source = sources.find((s) => s.id === quote.source);
          if (!source) return null;
          return (
            <li key={i}>
              <q lang="lt" className="whitespace-pre-line text-[#142e29]">
                {quote.text}
              </q>
              <span className="mt-1 block">
                {source.speaker && `${source.speaker} · `}
                {/^https?:\/\//.test(source.url) ? (
                  <a href={source.url} target="_blank" rel="noopener noreferrer" className="text-blue-700 underline">
                    {source.title}
                  </a>
                ) : (
                  source.title
                )}{" "}
                · <span className="whitespace-nowrap">{source.date}</span>
              </span>
            </li>
          );
        })}
      </ul>
    </details>
  );
}

function Part({ title, claims, sources }: { title: string; claims: (Claim | null)[]; sources: Source[] }) {
  const { lang } = useLang();
  const shown = claims.filter((c) => c !== null);
  if (!shown.length) return null;
  return (
    <section>
      <h3 className="mb-2 font-semibold">{title}</h3>
      <div className="space-y-3">
        {shown.map((claim, i) => (
          <div key={i}>
            <p className="leading-relaxed">{claim[lang]}</p>
            <Quotes claim={claim} sources={sources} />
          </div>
        ))}
      </div>
    </section>
  );
}

function Arguments({ title, claims, sources }: { title: string; claims: Claim[]; sources: Source[] }) {
  const { t, lang } = useLang();
  if (!claims.length) return null;
  return (
    <section>
      <h3 className="mb-2 font-semibold">{title}</h3>
      <ul className="space-y-4">
        {claims.map((claim, i) => {
          const by = sources.find((s) => s.id === claim.quotes[0]?.source);
          return (
            <li key={i}>
              {by?.speaker && (
                <p className="text-sm text-[#50665e]">
                  <strong className="font-semibold text-[#142e29]">
                    {by.mp_id ? <MpName id={by.mp_id} name={by.speaker} /> : by.speaker}
                  </strong>
                  {by.fraction && ` · ${by.fraction}`}
                  {by.choice && ` · ${t.explanation.voted(t.choices[by.choice] ?? by.choice)}`}
                </p>
              )}
              <p className="leading-relaxed">{claim[lang]}</p>
              <Quotes claim={claim} sources={sources} />
            </li>
          );
        })}
      </ul>
    </section>
  );
}

const Row = ({ children }: { children: ReactNode }) => (
  <div className="grid gap-x-10 gap-y-6 border-t border-[#e1e8e3] pt-6 empty:hidden md:grid-cols-2">{children}</div>
);

export function Explanation({ written, alternative }: { written: VoteExplanation; alternative: boolean }) {
  const { t, lang } = useLang();
  const e = t.explanation;
  const { sources } = written;
  const argued = written.supporters.length + written.critics.length > 0;
  return (
    <section aria-labelledby="explanation" className="vote-explanation mt-9 rounded-3xl border border-[#dbe4dc] bg-white p-5 sm:p-8">
      <div>
        <h2 id="explanation" className="text-sm font-medium text-[#00765c]">
          {e.title}
        </h2>
        <p className="mt-3 mb-2 max-w-4xl text-xl leading-relaxed text-pretty sm:text-2xl">
          {written.summary[lang]}
        </p>
        <Quotes claim={written.summary} sources={sources} />
      </div>
      <div className="vote-analysis">
        <Row>
          <Part title={e.proposal} claims={written.proposal} sources={sources} />
          <Part title={e.effect} claims={written.effect} sources={sources} />
        </Row>
        <Row>
          <Part title={alternative ? e.meantA : e.meantFor} claims={[written.voting_for]} sources={sources} />
          <Part title={alternative ? e.meantB : e.meantAgainst} claims={[written.voting_against]} sources={sources} />
        </Row>
        <Row>
          <Arguments title={e.supporters} claims={written.supporters} sources={sources} />
          <Arguments title={e.critics} claims={written.critics} sources={sources} />
        </Row>
        {alternative && argued && <p className="text-sm text-[#50665e]">{e.aboutBill}</p>}
        <Row>
          <Part title={e.next} claims={written.next} sources={sources} />
        </Row>
      </div>
      <footer className="space-y-3 border-t border-[#e1e8e3] pt-4 text-sm leading-relaxed text-[#50665e]">
        {written.gaps.length > 0 && (
          <div>
            <h3 className="font-semibold text-[#142e29]">{e.missing}</h3>
            <ul className="list-disc pl-5">
              {written.gaps.map((gap) => e.gaps[gap] && <li key={gap}>{e.gaps[gap]}</li>)}
            </ul>
          </div>
        )}
        <p>
          {e.note(written.written_at)} {written.reviewed ? e.reviewed : e.unreviewed}
        </p>
      </footer>
    </section>
  );
}
