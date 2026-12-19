// The reviewed YouTube interviews (?p=interviu) and one interview's transcript
// (?interview=<video id>): who said what, each passage with a link to its moment
// in the recording. A voice nobody named stays unnamed here too.
import { Fragment, type ReactNode, useEffect, useState } from "react";
import { ApiError, getInterview, getInterviews, type Interview, type InterviewView } from "./api/client";
import SiteHeader from "./SiteHeader";
import { useLang } from "./i18n";
import { MpName } from "./mp";
import "./interviews.css";

const lt = {
  title: "Interviu",
  intro:
    "Seimo narių pokalbiai YouTube. Kalbą užrašė kompiuteris, o kas kalba, nurodė įrašo pasiklausęs žmogus. Įrašas rodo, kas pasakyta, bet ne tai, ar pasakyta tiesa.",
  person: "Kalbantysis",
  everyone: "Visi",
  none: "Peržiūrėtų interviu dar nėra.",
  noneNamed: "Seimo nariui nepriskirtas nė vienas balsas.",
  loading: "Kraunama…",
  failed: "Nepavyko įkelti.",
  missing: "Tokio interviu nėra.",
  all: "Visi interviu",
  watch: "Žiūrėti YouTube",
  unknown: "Kalbėtojas nenustatytas",
  machine: "Nuorašą sukūrė kalbos atpažinimo programa, todėl jame yra klaidų. Prieš cituodami pasiklausykite įrašo.",
  listen: (at: string) => `Klausytis nuo ${at}`,
  minutes: (n: number) => `${n} min`,
  show: "Rodyti",
};
const en: typeof lt = {
  title: "Interviews",
  intro:
    "Conversations with MPs on YouTube. A computer wrote down the speech, and a person who listened to the recording said who speaks. A recording shows what was said, not whether it is true.",
  person: "Speaker",
  everyone: "Everyone",
  none: "No reviewed interviews yet.",
  noneNamed: "No voice was identified as an MP's.",
  loading: "Loading…",
  failed: "Could not load.",
  missing: "No such interview.",
  all: "All interviews",
  watch: "Watch on YouTube",
  unknown: "Speaker not identified",
  machine: "The transcript was made by speech recognition and contains mistakes. Listen to the recording before quoting it.",
  listen: (at) => `Listen from ${at}`,
  minutes: (n) => `${n} min`,
  show: "Show",
};
const useWords = () => (useLang().lang === "lt" ? lt : en);

export function clock(seconds: number): string {
  const whole = Math.floor(seconds);
  const [h, m, s] = [Math.floor(whole / 3600), Math.floor(whole / 60) % 60, whole % 60];
  const two = (n: number) => String(n).padStart(2, "0");
  return h ? `${h}:${two(m)}:${two(s)}` : `${m}:${two(s)}`;
}

function Frame({ children }: { children: ReactNode }) {
  const { t, lang } = useLang();
  return (
    <div className="interviews-page">
      <SiteHeader>
        <a href="?list=">{lang === "lt" ? "Partijos" : "Parties"}</a>
        <a href="?chat=1">{t.text.askYourOwn}</a>
      </SiteHeader>
      <main>{children}</main>
    </div>
  );
}

function useFound<T>(load: () => Promise<T>) {
  const [found, setFound] = useState<T | null>(null);
  const [problem, setProblem] = useState<"missing" | "failed" | null>(null);
  useEffect(() => {
    load().then(setFound, (e) => setProblem(e instanceof ApiError && [404, 422].includes(e.status) ? "missing" : "failed"));
    // Each page shows one thing for as long as it is open.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return { found, problem };
}

export function InterviewsPage() {
  const w = useWords();
  const { found, problem } = useFound(getInterviews);
  const [person, setPerson] = useState("");
  const mps = new Map(
    (found ?? []).flatMap((i) => i.speakers.filter((s) => s.mp_id !== null).map((s) => [String(s.mp_id), s.name])),
  );
  const shown = (found ?? []).filter((i) => !person || i.speakers.some((s) => String(s.mp_id) === person));
  return (
    <Frame>
      <h1>{w.title}</h1>
      <p className="interviews-intro">{w.intro}</p>
      {problem && <p role="alert">{w.failed}</p>}
      {!found && !problem && <p>{w.loading}</p>}
      {found && !found.length && <p>{w.none}</p>}
      {mps.size > 1 && (
        <label className="interviews-filter">
          {w.person}
          <select value={person} onChange={(e) => setPerson(e.target.value)}>
            <option value="">{w.everyone}</option>
            {[...mps].sort((a, b) => a[1].localeCompare(b[1], "lt")).map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
        </label>
      )}
      <ul className="interviews-list">
        {shown.map((i) => (
          <li key={i.video_id}>
            <Facts interview={i} />
            <h2 lang="lt">
              <a href={`?interview=${i.video_id}`}>{i.title}</a>
            </h2>
            <Speakers interview={i} />
          </li>
        ))}
      </ul>
    </Frame>
  );
}

function Facts({ interview: i }: { interview: Interview }) {
  const w = useWords();
  return (
    <p className="interviews-facts">
      {[i.published, i.channel, i.duration && w.minutes(Math.max(1, Math.round(i.duration / 60)))].filter(Boolean).join(" · ")}
    </p>
  );
}

function Speakers({ interview }: { interview: Interview }) {
  const w = useWords();
  if (!interview.speakers.length) return <p className="interviews-facts">{w.noneNamed}</p>;
  return (
    <p>
      {interview.speakers.map((s, n) => (
        <Fragment key={s.name}>
          {n > 0 && ", "}
          {s.mp_id === null ? s.name : <MpName id={s.mp_id} name={s.name} />}
        </Fragment>
      ))}
    </p>
  );
}

export function InterviewPage({ id }: { id: string }) {
  const w = useWords();
  const { found, problem } = useFound<InterviewView>(() => getInterview(id));
  const [person, setPerson] = useState("");
  // A link to a moment (#t123) is followed once the passages are there.
  useEffect(() => {
    if (found && window.location.hash) document.getElementById(window.location.hash.slice(1))?.scrollIntoView();
  }, [found]);
  return (
    <Frame>
      <a className="interviews-back" href="?p=interviu">
        ← {w.all}
      </a>
      {problem && <p role="alert">{w[problem]}</p>}
      {!found && !problem && <p>{w.loading}</p>}
      {found && (
        <>
          <h1 lang="lt">{found.title}</h1>
          <Facts interview={found} />
          <Speakers interview={found} />
          {/^https?:\/\//i.test(found.url) && (
            <a className="interviews-watch" href={found.url} target="_blank" rel="noopener noreferrer">
              {w.watch} ↗
            </a>
          )}
          <p className="interviews-note">{w.machine}</p>
          {found.speakers.length > 0 && (
            <label className="interviews-filter">
              {w.show}
              <select value={person} onChange={(e) => setPerson(e.target.value)}>
                <option value="">{w.everyone}</option>
                {found.speakers.map((s) => (
                  <option key={s.name}>{s.name}</option>
                ))}
              </select>
            </label>
          )}
          <ol className="transcript">
            {found.passages
              .map((p, idx) => ({ p, idx }))
              .filter(({ p }) => !person || p.speaker === person)
              .map(({ p, idx }, n, all) => (
                <li key={`${idx}-${p.start}`} id={`t${p.start}`}>
                  {/^https?:\/\//i.test(p.url) ? (
                    <a
                      href={p.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      aria-label={w.listen(clock(p.start))}
                    >
                      {clock(p.start)}
                    </a>
                  ) : (
                    <span>{clock(p.start)}</span>
                  )}
                  <div>
                    {(n === 0 || all[n - 1].p.speaker !== p.speaker) && (
                      <h2 className={p.speaker ? undefined : "unnamed"}>
                        {p.speaker && p.mp_id !== null ? <MpName id={p.mp_id} name={p.speaker} /> : (p.speaker ?? w.unknown)}
                      </h2>
                    )}
                    <p lang="lt">{p.text}</p>
                  </div>
                </li>
              ))}
          </ol>
        </>
      )}
    </Frame>
  );
}
