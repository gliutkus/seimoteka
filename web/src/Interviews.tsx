import { Fragment, type ReactNode, useEffect, useState } from "react";
import { getInterviews, type Interview } from "./api/client";
import SiteHeader from "./SiteHeader";
import { useLang } from "./i18n";
import { MpName } from "./mp";
import "./interviews.css";

const PAGE_SIZE = 20;

const lt = {
  title: "Interviu",
  intro:
    "Čia rasite transkribuotus „YouTube“ pokalbius. Kalbėtojus nustatė įrašo klausęsis žmogus arba, kur taip pažymėta, jie atpažinti pagal balsą.",
  person: "Kalbantysis",
  everyone: "Visi",
  channel: "Kanalas",
  channels: "Visi kanalai",
  from: "Data nuo",
  to: "Data iki",
  clear: "Išvalyti",
  sort: "Rikiuoti",
  newest: "Naujausi pirmiausia",
  oldest: "Seniausi pirmiausia",
  previous: "Ankstesnis",
  next: "Kitas",
  pages: "Interviu puslapiai",
  of: "iš",
  invalid: "Pradžios data negali būti vėlesnė už pabaigos datą.",
  empty: "Pagal pasirinktus filtrus interviu nerasta.",
  none: "Peržiūrėtų interviu dar nėra.",
  noneNamed: "Kalbėtojai nenustatyti.",
  byVoice: "atpažinta pagal balsą",
  loading: "Kraunama…",
  failed: "Nepavyko įkelti.",
  watch: "Žiūrėti YouTube",
  minutes: (n: number) => `${n} min`,
};
const en: typeof lt = {
  title: "Interviews",
  intro:
    "These YouTube interviews have been transcribed. The speakers were identified by a person who listened to the recording or, where marked, recognised by voice.",
  person: "Speaker",
  everyone: "Everyone",
  channel: "Channel",
  channels: "All channels",
  from: "Published from",
  to: "Published to",
  clear: "Clear",
  sort: "Sort by",
  newest: "Newest first",
  oldest: "Oldest first",
  previous: "Previous",
  next: "Next",
  pages: "Interview pages",
  of: "of",
  invalid: "The start date must be on or before the end date.",
  empty: "No interviews match these filters.",
  none: "No reviewed interviews yet.",
  noneNamed: "No speakers identified.",
  byVoice: "recognised by voice",
  loading: "Loading…",
  failed: "Could not load.",
  watch: "Watch on YouTube",
  minutes: (n) => `${n} min`,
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

export function InterviewsPage() {
  const w = useWords();
  const [found, setFound] = useState<Interview[] | null>(null);
  const [problem, setProblem] = useState(false);
  const selected = new URLSearchParams(window.location.search).get("interview");
  const seconds = /^#t(\d+)$/.exec(window.location.hash)?.[1];
  useEffect(() => {
    getInterviews().then(setFound, () => setProblem(true));
  }, []);
  useEffect(() => {
    if (found && selected) document.getElementById(`episode-${selected}`)?.scrollIntoView();
  }, [found, selected]);
  const [person, setPerson] = useState("");
  const [channel, setChannel] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [oldest, setOldest] = useState(false);
  const [requestedPage, setPage] = useState<number | null>(null);
  const invalid = from && to && from > to;
  const channels = [...new Set(found?.map((i) => i.channel))].sort((a, b) => a.localeCompare(b, "lt"));
  const mps = new Map(
    (found ?? []).flatMap((i) => i.speakers.filter((s) => s.mp_id !== null).map((s) => [String(s.mp_id), s.name])),
  );
  const shown = (found ?? []).filter((i) =>
    (!person || i.speakers.some((s) => String(s.mp_id) === person)) &&
    (!channel || i.channel === channel) &&
    (!from || (i.published && i.published >= from)) &&
    (!to || (i.published && i.published <= to))
  );
  shown.sort((a, b) => {
    if (!a.published || !b.published) return Number(!!b.published) - Number(!!a.published);
    return (oldest ? 1 : -1) * a.published.localeCompare(b.published);
  });
  const linkedIndex = selected ? shown.findIndex((i) => i.video_id === selected) : 0;
  const page = requestedPage ?? Math.floor(Math.max(0, linkedIndex) / PAGE_SIZE);
  const start = page * PAGE_SIZE;
  const visible = shown.slice(start, start + PAGE_SIZE);
  function goTo(next: number) {
    setPage(next);
    document.getElementById("episode-order")?.focus();
    document.getElementById("episode-order")?.scrollIntoView({ block: "start" });
  }
  function clear() {
    setPage(0);
    setPerson("");
    setChannel("");
    setFrom("");
    setTo("");
  }
  return (
    <Frame>
      <h1>{w.title}</h1>
      <p className="interviews-intro">{w.intro}</p>
      {problem && <p role="alert">{w.failed}</p>}
      {!found && !problem && <p>{w.loading}</p>}
      {found && !found.length && <p>{w.none}</p>}
      {!!found?.length && (
        <>
          <div className="interviews-filter" onChange={() => setPage(0)}>
            <label>
              {w.person}
              <select value={person} onChange={(e) => setPerson(e.target.value)}>
                <option value="">{w.everyone}</option>
                {[...mps].sort((a, b) => a[1].localeCompare(b[1], "lt")).map(([id, name]) => (
                  <option key={id} value={id}>{name}</option>
                ))}
              </select>
            </label>
            <label>
              {w.channel}
              <select value={channel} onChange={(e) => setChannel(e.target.value)}>
                <option value="">{w.channels}</option>
                {channels.map((name) => <option key={name}>{name}</option>)}
              </select>
            </label>
            <label>
              {w.from}
              <input type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} />
            </label>
            <label>
              {w.to}
              <input type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} />
            </label>
            <button type="button" disabled={!person && !channel && !from && !to} onClick={clear}>{w.clear}</button>
          </div>
          <div className="episode-order" id="episode-order" tabIndex={-1}>
            <span role="status">{shown.length ? `${start + 1}–${start + visible.length} ${w.of} ${shown.length}` : ""}</span>
            <select aria-label={w.sort} value={oldest ? "oldest" : "newest"} onChange={(e) => {
              setOldest(e.target.value === "oldest");
              setPage(0);
            }}>
              <option value="newest">{w.newest}</option>
              <option value="oldest">{w.oldest}</option>
            </select>
          </div>
          {invalid ? <p role="alert">{w.invalid}</p> : !shown.length && <p role="status">{w.empty}</p>}
        </>
      )}
      <ul className="interviews-list">
        {visible.map((i) => (
          <li key={i.video_id} id={`episode-${i.video_id}`} className={selected === i.video_id ? "selected" : undefined}>
            <div className="episode-meta">
              <Facts interview={i} />
              <a
                className="interviews-watch"
                href={`https://www.youtube.com/watch?v=${encodeURIComponent(i.video_id)}${selected === i.video_id && seconds ? `&t=${seconds}s` : ""}`}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={`${w.watch}: ${i.title}`}
              >
                {w.watch} ↗
              </a>
            </div>
            <h2 lang="lt">{i.title}</h2>
            <Speakers interview={i} />
          </li>
        ))}
      </ul>
      {shown.length > PAGE_SIZE && (
        <nav className="episode-pages" aria-label={w.pages}>
          <button disabled={page === 0} onClick={() => goTo(page - 1)}>← {w.previous}</button>
          <span>{page + 1} {w.of} {Math.ceil(shown.length / PAGE_SIZE)}</span>
          <button disabled={start + PAGE_SIZE >= shown.length} onClick={() => goTo(page + 1)}>{w.next} →</button>
        </nav>
      )}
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
          {s.by_voice && ` (${w.byVoice})`}
        </Fragment>
      ))}
    </p>
  );
}
