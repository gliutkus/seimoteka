import "./daily.css";
import { useEffect, useRef, useState } from "react";
import { useLang } from "./i18n";

type Index = Record<string, [number, number]>;
type Vote = { id: number; time: string; title: string | null; motion: string | null; result: string | null };
type Item = { time: string | null; title: string; stage: string | null; url: string };
type Month = Record<string, { votes: Vote[]; agenda: Item[] }>;
type Lead = {
  id: number;
  day: string;
  title: string;
  result: string;
  for: number;
  against: number;
  abstain: number;
  lt: string | null;
  en: string | null;
};
type Now = { lead: Lead | null; sittings: { day: string; time: string }[]; checked: string | null };
const iso = (d: Date) => d.toISOString().slice(0, 10);
const date = (key: string) => new Date(key + "T00:00:00Z");
const shift = (key: string, n: number) => iso(new Date(date(key).getTime() + n * 86400000));
function todayInVilnius() {
  return new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Vilnius" }).format(new Date());
}

const briefCache = new Map<string, Promise<unknown>>();

function fetchBrief<T>(key: string): Promise<T> {
  const cached = briefCache.get(key);
  if (cached) return cached as Promise<T>;
  const req = fetch("/brief/" + key + ".json").then((res) => {
    if (!res.ok) throw Error();
    return res.json() as Promise<T>;
  });
  req.catch(() => briefCache.delete(key));
  briefCache.set(key, req);
  return req;
}

function useFile<T>(key: string) {
  const [state, set] = useState<{ key: string; data?: T; failed?: boolean }>();
  useEffect(() => {
    if (!key) return;
    let active = true;
    fetchBrief<T>(key)
      .then((data) => {
        if (active) set({ key, data });
      })
      .catch(() => {
        if (active) set({ key, failed: true });
      });
    return () => {
      active = false;
    };
  }, [key]);
  return state?.key === key ? state : undefined;
}

const PAGE_SIZE = 10;

function Records({ day, kind, index, empty }: { day: string; kind: "votes" | "agenda"; index: Index; empty?: string }) {
  const { lang, t } = useLang();
  const lt = lang === "lt";
  const count = index[day]?.[kind === "votes" ? 0 : 1] ?? 0;
  const month = useFile<Month>(count ? day.slice(0, 7) : "");
  const [page, setPage] = useState(1);
  const top = useRef<HTMLElement>(null);
  if (!count)
    return (
      <p className="daily-empty">
        {empty ?? (kind === "votes"
          ? lt
            ? "Šios dienos balsavimų įrašų neturime."
            : "No voting records available for this date."
          : lt
            ? "Šios dienos darbotvarkės neturime."
            : "No agenda available for this date.")}
      </p>
    );
  if (!month) return <p>{t.record.loading}</p>;
  const rows = month.data?.[day]?.[kind];
  if (!rows?.length) return <p>{t.record.failed}</p>;
  const total = rows.length;
  const pages = Math.ceil(total / PAGE_SIZE);
  const start = (page - 1) * PAGE_SIZE;
  const end = Math.min(start + PAGE_SIZE, rows.length);
  const numbers = Array.from({ length: pages }, (_, i) => i + 1).filter(
    (n) => pages <= 7 || n === 1 || n === pages || Math.abs(n - page) <= 1,
  );
  function pager(bottom: boolean) {
    if (pages <= 1) return null;
    const label = kind === "votes" ? (lt ? "Balsavimai" : "Votes") : (lt ? "Darbotvarkė" : "Agenda");
    function go(n: number) {
      setPage(n);
      if (bottom) {
        top.current?.focus({ preventScroll: true });
        top.current?.scrollIntoView({ block: "start" });
      }
    }
    return (
      <nav className="brief-pages" aria-label={`${label} · ${day}`} ref={bottom ? undefined : top} tabIndex={-1}>
        <span aria-live={bottom ? "off" : "polite"}>{start + 1}–{end} {lt ? "iš" : "of"} {total}</span>
        <div>
          <button disabled={page === 1} onClick={() => go(page - 1)} aria-label={lt ? "Ankstesnis puslapis" : "Previous page"}>←</button>
          {numbers.map((n, i) => (
            <span key={n}>
              {i > 0 && n - numbers[i - 1] > 1 && <span aria-hidden="true">…</span>}
              <button onClick={() => go(n)} aria-current={page === n ? "page" : undefined}
                aria-label={`${lt ? "Puslapis" : "Page"} ${n}`}>{n}</button>
            </span>
          ))}
          <button disabled={page === pages} onClick={() => go(page + 1)} aria-label={lt ? "Kitas puslapis" : "Next page"}>→</button>
        </div>
      </nav>
    );
  }
  return (
    <>
      {pager(false)}
      <ol start={start + 1}>
        {rows.slice(start, end).map((row, i) => {
          const vote = "id" in row;
          const url = vote ? "?v=" + row.id : row.url;
          const href = vote || /^https?:\/\//.test(url) ? url : undefined;
          const label = vote ? row.result : row.stage;
          const body = (
            <>
              <span>
                {row.time || "—"} {label && <b> · {label}</b>}
              </span>
              <strong>
                {row.title ?? t.record.noSubject}
                {href ? " ↗" : ""}
              </strong>
              {vote && row.motion && row.motion !== row.title && <small>{row.motion}</small>}
            </>
          );
          return (
            <li key={vote ? row.id : `${row.time ?? ""}-${i}`}>
              {href ? (
                <a className="brief-row" href={href}>
                  {body}
                </a>
              ) : (
                <div className="brief-row">{body}</div>
              )}
            </li>
          );
        })}
      </ol>
      {pager(true)}
    </>
  );
}

export default function Daily() {
  const { lang, t } = useLang();
  const lt = lang === "lt";
  const today = todayInVilnius();
  const [selected, select] = useState(today);
  const [month, setMonth] = useState(today.slice(0, 7));
  const source = useFile<Index>("index");
  const index = source?.data;
  const dates = Object.keys(index ?? {}).sort();
  const latest = (col: number) => dates.filter((k) => index?.[k][col]).at(-1);
  const latestVote = latest(0),
    latestAgenda = latest(1);
  const now = useFile<Now>("now")?.data;
  const lead = now?.lead;
  // "No sitting" is said only when the Seimas was asked since yesterday.
  const fresh = !!now?.checked && now.checked >= shift(today, -1);
  const first = month + "-01";
  const offset = (date(first).getUTCDay() + 6) % 7;
  const prev = shift(selected, -1);
  const fmt = (key: string, opts: Intl.DateTimeFormatOptions) =>
    date(key).toLocaleDateString(t.locale, { ...opts, timeZone: "UTC" });
  const short = (key: string) => fmt(key, { month: "long", day: "numeric" });
  const jump = (day: string) => {
    select(day);
    setMonth(day.slice(0, 7));
  };
  const isToday = selected === today;
  const planned = now?.sittings.filter((s) => s.day === selected) ?? [];
  const next = now?.sittings.find((s) => s.day > today);
  function noAgenda() {
    if (selected < today || !now?.checked) return undefined;
    if (!fresh)
      return lt
        ? `Seimo darbotvarkių šiuo metu nepavyksta patikrinti. Paskutinį kartą tikrinta ${short(now.checked)}`
        : `The Seimas agendas cannot be checked at the moment. Last checked on ${short(now.checked)}.`;
    if (planned.length) {
      const times = planned.map((s) => s.time).join(lt ? " ir " : " and ");
      return lt
        ? `Posėdis numatytas ${times}. Darbotvarkė dar nepaskelbta.`
        : `A sitting is planned at ${times}. Its agenda is not published yet.`;
    }
    if (!isToday) return undefined;
    if (!next) return lt ? "Šiandien posėdžio nėra." : "No sitting today.";
    return lt
      ? `Šiandien posėdžio nėra. Kitas numatytas ${short(next.day)}, ${next.time}.`
      : `No sitting today. The next one is planned for ${short(next.day)}, ${next.time}.`;
  }
  const available = !!index?.[selected];
  const fallback = isToday && !index?.[prev]?.[0] && !available && latestVote && latestVote < prev;
  return (
    <div className="daily">
      <div className="daily-grid">
        <article className="lead">
          {lead && (
            <>
              <div className="eyebrow">
                {lt ? "Paskutinė balsavimų diena" : "Latest day of votes"} <span>· {lead.day}</span>
              </div>
              <h2>{lead.title.replace(/ \(Nr\. .*\)$/, "")}</h2>
              {(lt ? lead.lt : lead.en) && <p>{lt ? lead.lt : lead.en}</p>}
              <p>
                {lt
                  ? `Už – ${lead.for}, prieš – ${lead.against}, susilaikė – ${lead.abstain}. Rezultatas: ${lead.result}.`
                  : `For – ${lead.for}, against – ${lead.against}, abstained – ${lead.abstain}. Published result: ${lead.result}.`}
              </p>
              <a href={"?v=" + lead.id}>
                {lt ? "Kaip balsavo Seimo nariai?" : "How did MPs vote?"} <span>→</span>
              </a>
            </>
          )}
        </article>
        <section className="calendar" aria-label={lt ? "Posėdžių kalendorius" : "Sitting calendar"}>
          <div className="cal-top">
            <h2>{fmt(first, { month: "long", year: "numeric" })}</h2>
            <button onClick={() => jump(today)}>{lt ? "Šiandien" : "Today"}</button>
            <button
              aria-label={lt ? "Ankstesnis mėnuo" : "Previous month"}
              onClick={() => setMonth(shift(first, -1).slice(0, 7))}
            >
              ‹
            </button>
            <button
              aria-label={lt ? "Kitas mėnuo" : "Next month"}
              onClick={() => setMonth(shift(first, 32).slice(0, 7))}
            >
              ›
            </button>
          </div>
          <div className="cal-grid">
            {(lt ? ["Pr", "An", "Tr", "Kt", "Pn", "Št", "Sk"] : ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]).map((x) => (
              <span key={x}>{x}</span>
            ))}
            {Array.from({ length: 31 }, (_, i) => shift(first, i))
              .filter((x) => x.startsWith(month))
              .map((day, i) => (
                <button
                  key={day}
                  aria-label={day + (index?.[day] ? (lt ? " · yra įrašų" : " · records available") : "")}
                  aria-pressed={selected === day}
                  aria-current={day === today ? "date" : undefined}
                  className={index?.[day] ? "has-data" : ""}
                  style={i === 0 ? { gridColumnStart: offset + 1 } : undefined}
                  onClick={() => jump(day)}
                >
                  {i + 1}
                </button>
              ))}
          </div>
          <p>
            <i /> {lt ? "Yra balsavimų arba darbotvarkė" : "Votes or agenda available"}
          </p>
        </section>
      </div>
      <section className="morning" aria-live="polite">
        <div className="brief-title">
          <h2>{isToday ? (lt ? "Ryto apžvalga" : "Morning brief") : lt ? "Dienos apžvalga" : "Daily brief"}</h2>
          <span>{fmt(selected, { year: "numeric", month: "long", day: "numeric", weekday: "long" })}</span>
        </div>
        {source?.failed ? (
          <p role="status">{t.record.failed}</p>
        ) : !index ? (
          <p>{t.record.loading}</p>
        ) : (
          <>
            <div className="quick">
              {latestVote && (
                <button onClick={() => jump(latestVote)}>
                  {lt ? "Naujausi balsavimai" : "Latest votes"} · {short(latestVote)} ↗
                </button>
              )}
              {latestAgenda && (
                <button onClick={() => jump(latestAgenda)}>
                  {lt ? "Naujausia darbotvarkė" : "Latest agenda"} · {short(latestAgenda)} ↗
                </button>
              )}
            </div>
            <div className="brief-grid">
              <section>
                <h3>
                  {isToday ? (lt ? "Vakarykščiai balsavimai" : "Yesterday’s votes") : lt ? "Balsavimai" : "Votes"}{" "}
                  <span>{index[isToday ? prev : selected]?.[0] || ""}</span>
                </h3>
                <Records key={isToday ? prev : selected} day={isToday ? prev : selected} kind="votes" index={index} />
              </section>
              <section>
                <h3>
                  {isToday
                    ? lt
                      ? "Šiandienos darbotvarkė"
                      : "Today’s agenda"
                    : lt
                      ? "Planuota darbotvarkė"
                      : "Scheduled agenda"}{" "}
                  <span>{index[selected]?.[1] || ""}</span>
                </h3>
                <Records key={selected} day={selected} kind="agenda" index={index} empty={noAgenda()} />
              </section>
            </div>
            {fallback && (
              <section>
                <h3>
                  {lt ? "Paskutinės posėdžių dienos balsavimai" : "Latest recorded votes"} · {latestVote}
                </h3>
                <Records day={latestVote} kind="votes" index={index} />
              </section>
            )}
            {isToday && available && index[selected][0] > 0 && (
              <section>
                <h3>{lt ? "Šiandienos balsavimai" : "Today’s votes"}</h3>
                <Records day={selected} kind="votes" index={index} />
              </section>
            )}
          </>
        )}
      </section>
    </div>
  );
}
