import { useEffect, useMemo, useState } from "react";
import SiteHeader from "./SiteHeader";
import { useLang } from "./i18n";
import { MpPortrait } from "./MpPortrait";
import { percent } from "./mp";
import "./parties.css";

type Party = { id: number; name: string; size: number; serving: number };
type Vote = [number, string, string | null, string | null, string | null, string | null, string | null];
type Data = {
  page: number;
  slogan: string;
  passages: { heading: string | null; text: string }[];
  members: { id: number; name: string; start: string; end: string | null; voted: number; listed: number }[];
  counts: Record<number, number[]>;
};
const choices = ["uz", "pries", "susilaike", "a", "b", "nebalsavo"];
const topics = [
  [/pensij/iu, "Pensijos", "Pensions"],
  [/švietim|mokykl|mokytoj/iu, "Švietimas", "Education"],
  [/sveikat|ligonin|gydytoj/iu, "Sveikata", "Health"],
  [/gynyb|krašto apsaug|kariuomen/iu, "Gynyba", "Defence"],
  [/šeim|vaikų|vaikams|vaiko/iu, "Šeima", "Family"],
  [/mokes[čt]|apmokest/iu, "Mokesčiai", "Tax"],
  [/energij|energetik|elektros/iu, "Energetika", "Energy"],
  [/migracij|užsieniečių/iu, "Migracija", "Migration"],
  [/žemės ūk|ūkinink/iu, "Žemės ūkis", "Agriculture"],
  [/miškų|miškus|miškams/iu, "Miškai", "Forests"],
  [/būst/iu, "Būstas", "Housing"],
  [/geležinkel|kelių priežiūr|transport/iu, "Transportas", "Transport"],
  [/korupcij/iu, "Korupcija", "Corruption"],
  [/darbo užmokes|atlyginim/iu, "Atlyginimai", "Pay"],
  [/rinkimų/iu, "Rinkimai", "Elections"],
] as const;
const fold = (s: string) => s.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "").trim();
const canonical = (s: string) => fold(s).replace(/[–—\s-]/g, "");
const partyCache = new Map<string, Promise<unknown>>();

function fetchPartyData<T>(key: string): Promise<T> {
  const cached = partyCache.get(key);
  if (cached) return cached as Promise<T>;
  const req = fetch("/parties/" + key + ".json").then((r) => {
    if (!r.ok) throw Error();
    return r.json() as Promise<T>;
  });
  req.catch(() => partyCache.delete(key));
  partyCache.set(key, req);
  return req;
}

function useData<T>(key: string): { value?: T; failed?: boolean } {
  const [state, set] = useState<{ key: string; value?: T; failed?: boolean }>({ key: "" });
  useEffect(() => {
    if (!key) return;
    let active = true;
    fetchPartyData<T>(key)
      .then((value) => {
        if (active) set({ key, value });
      })
      .catch(() => {
        if (active) set({ key, failed: true });
      });
    return () => {
      active = false;
    };
  }, [key]);
  return state.key === key ? state : {};
}
export function ProfileLink({ name }: { name: string }) {
  const { lang } = useLang();
  const { value } = useData<Party[]>("index");
  const party = value?.find((p) => canonical(p.name) === canonical(name));
  return (
    <a
      className="mb-6 inline-block rounded-xl bg-[#00765c] px-4 py-2 text-sm font-medium text-white"
      href={party ? `?list=${party.id}` : "?list="}
    >
      {party
        ? lang === "lt"
          ? "Partijos profilis ir pažadai"
          : "Party profile and promises"
        : lang === "lt"
          ? "Visos partijos"
          : "All parties"}{" "}
      →
    </a>
  );
}

export default function Parties({ id }: { id: number }) {
  const { lang, t } = useLang(),
    lt = lang === "lt";
  const index = useData<Party[]>("index");
  const party = index.value?.find((p) => p.id === id);
  const data = useData<Data>(party ? String(id) : "");
  const votes = useData<Vote[]>(party ? "votes" : "");
  const [q, setQ] = useState("");
  const archive = new URLSearchParams(location.search).has("archive");
  const match = index.value?.filter((p) => (archive || p.serving > 0) && fold(p.name).includes(fold(q)));
  return (
    <div className="parties">
      <div className="parties-header">
        <SiteHeader />
      </div>
      <main>
        <a className="back" href={id ? (archive ? "?list=&archive" : "?list=") : "/"}>
          ← {id ? (lt ? "Partijos" : "Parties") : lt ? "Pradžia" : "Home"}
        </a>
        {index.failed || data.failed || votes.failed ? (
          <p role="alert">{t.record.failed}</p>
        ) : !index.value ? (
          <p>{t.record.loading}</p>
        ) : !id ? (
          <>
            <div className="kicker">
              {archive
                ? lt
                  ? "2024 m. Seimo rinkimai"
                  : "2024 parliamentary election"
                : lt
                  ? "2024–2028 m. Seimas"
                  : "2024–2028 Seimas"}
            </div>
            <h1>{lt ? "Partijos ir pažadai" : "Parties and promises"}</h1>
            <div className="party-scope">
              <span>
                {archive
                  ? lt
                    ? "Visi 2024 m. rinkimų sąrašai"
                    : "All 2024 electoral lists"
                  : lt
                    ? "Partijos, iškėlusios bent vieną dabar pareigas einantį Seimo narį."
                    : "Parties that nominated at least one serving MP."}
              </span>
              <a href={archive ? "?list=" : "?list=&archive"}>
                {archive
                  ? lt
                    ? "Tik Seime"
                    : "In Parliament only"
                  : lt
                    ? "2024 m. programų archyvas"
                    : "2024 programme archive"}{" "}
                →
              </a>
            </div>
            <input
              type="search"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder={lt ? "Ieškoti partijos" : "Find a party"}
              aria-label={lt ? "Ieškoti partijos" : "Find a party"}
            />
            <div className="directory">
              {match
                ?.sort((a, b) => b.serving - a.serving)
                .map((p) => (
                  <a key={p.id} href={`?list=${p.id}${archive ? "&archive" : ""}`}>
                    <img src={`/parties/logos/${p.id}.png`} alt="" loading="lazy" />
                    <strong>{p.name}</strong>
                  </a>
                ))}
            </div>
            {!match?.length && <p>{lt ? "Nieko nerasta" : "No matches"}</p>}
          </>
        ) : !party ? (
          <p role="alert">{lt ? "Sąrašas nerastas" : "List not found"}</p>
        ) : !data.value || !votes.value ? (
          <p>{t.record.loading}</p>
        ) : (
          <Profile party={party} data={data.value} votes={votes.value} />
        )}
      </main>
    </div>
  );
}

function agreement(counts: number[]) {
  const cast = counts.slice(0, 5).reduce((a, b) => a + b, 0);
  return cast < 2 ? "other" : counts.slice(0, 5).includes(cast) ? "same" : "split";
}

function Profile({ party, data, votes }: { party: Party; data: Data; votes: Vote[] }) {
  const { lang, t } = useLang(),
    lt = lang === "lt";
  const [tab, setTab] = useState("promises");
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState("");
  const [limit, setLimit] = useState(12);
  const [topic, setTopic] = useState("");
  const recorded = useMemo(() => votes.filter((v) => data.counts[v[0]]), [votes, data.counts]);
  const { same, split } = useMemo(
    () => ({
      same: recorded.filter((v) => agreement(data.counts[v[0]]) === "same").length,
      split: recorded.filter((v) => agreement(data.counts[v[0]]) === "split").length,
    }),
    [recorded, data.counts],
  );
  const total = useMemo(() => data.members.reduce((a, m) => a + m.listed, 0), [data.members]);
  const voted = useMemo(() => data.members.reduce((a, m) => a + m.voted, 0), [data.members]);
  const pdf = "/parties/vrk-2024.pdf#page=" + data.page;
  const search = fold(q);
  const selected = useMemo(
    () =>
      recorded.filter(
        (v) =>
          (!filter || agreement(data.counts[v[0]]) === filter) &&
          fold([v[2], v[3], v[6]].join(" ")).includes(search),
      ),
    [recorded, data.counts, filter, search],
  );
  const taggedPassages = useMemo(
    () => data.passages.map((p, i) => ({ ...p, i, keys: topics.filter(([re]) => re.test(p.text)) })),
    [data.passages],
  );
  const votesByTopic = useMemo(() => {
    const byKey = new Map<string, Vote[]>();
    for (const [re, key] of topics) {
      byKey.set(
        key,
        votes.filter((v) => re.test(v[2] ?? "")),
      );
    }
    return byKey;
  }, [votes]);
  const passages = useMemo(
    () =>
      taggedPassages.filter(
        (p) =>
          fold(p.text + " " + (p.heading ?? "")).includes(search) &&
          (!topic || p.keys.some((k) => k[1] === topic)),
      ),
    [taggedPassages, search, topic],
  );
  const tabs = [
    ["promises", lt ? "Pažadų stebėsena" : "Promise tracker"],
    ["votes", lt ? "Balsavimai" : "Voting"],
    ["members", lt ? "Narių veikla" : "MP activity"],
  ];
  const members = useMemo(() => {
    const list = data.members.filter((m) => fold(m.name).includes(search));
    if (filter === "rate") list.sort((a, b) => b.voted / (b.listed || 1) - a.voted / (a.listed || 1));
    if (filter === "count") list.sort((a, b) => b.voted - a.voted);
    return list;
  }, [data.members, search, filter]);
  return (
    <>
      <div className="party-heading">
        <img src={`/parties/logos/${party.id}.png`} alt="" />
        <h1>{party.name}</h1>
      </div>
      {data.slogan && (
        <p lang="lt" className="slogan">
          „{data.slogan}“
        </p>
      )}
      <p>
        {lt ? "Duomenys iki" : "Records through"} {votes[0]?.[1]}.{" "}
        {lt
          ? "Rodomi 2024 m. šio sąrašo iškeltų Seimo narių balsai, nepriklausomai nuo vėlesnės frakcijos ar narystės."
          : "Votes by MPs nominated on this electoral list in 2024, regardless of later group or party membership."}
      </p>
      {recorded.length > 0 ? (
        <>
          <div className="metrics">
            {[
              [percent(total ? voted / total : null, t), lt ? "Dalyvavimas" : "Participation"],
              [same, lt ? "Balsavo vienodai" : "Unanimous votes"],
              [split, lt ? "Balsai išsiskyrė" : "Split votes"],
            ].map(([value, label]) => (
              <div key={label}>
                <strong>{value}</strong>
                {label}
              </div>
            ))}
          </div>
          <p className="fine">
            {lt
              ? "Dalyvavimas – balsų dalis iš visų įrašų vardiniuose sąrašuose. Vieningumui reikia bent dviejų balsų. Susilaikymas yra balsas, nebalsavimas neįskaitomas."
              : "Participation counts votes cast across all roll-call entries. Agreement requires two or more votes. Abstentions count, missing votes do not."}
          </p>
        </>
      ) : (
        <p className="fine">
          {lt ? "Šiam sąrašui priskirtų Seimo narių balsų nerasta." : "No MP votes attributed to this list."}
        </p>
      )}
      <nav>
        {tabs.map(([key, label]) => (
          <button
            key={key}
            aria-pressed={tab === key}
            onClick={() => {
              setTab(key);
              setQ("");
              setFilter("");
              setTopic("");
              setLimit(12);
            }}
          >
            {label}
          </button>
        ))}
      </nav>
      <div className="filters">
        <input
          type="search"
          aria-label={lt ? "Paieška" : "Search"}
          placeholder={lt ? "Ieškoti…" : "Search…"}
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        {tab === "votes" && (
          <select
            aria-label={lt ? "Vieningumas" : "Agreement"}
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          >
            <option value="">{lt ? "Visi balsavimai" : "All votes"}</option>
            <option value="same">{lt ? "Vienodai" : "Unanimous"}</option>
            <option value="split">{lt ? "Skirtingai" : "Split"}</option>
            <option value="other">{lt ? "Mažiau nei du balsai" : "Fewer than two votes"}</option>
          </select>
        )}
        {tab === "members" && (
          <select aria-label={lt ? "Rikiuoti" : "Sort"} value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="">{lt ? "Pavardė" : "Surname"}</option>
            <option value="rate">{lt ? "Dalyvavimo dalis" : "Participation rate"}</option>
            <option value="count">{lt ? "Balsų skaičius" : "Votes cast"}</option>
          </select>
        )}
        {tab === "promises" && (
          <select aria-label={lt ? "Tema" : "Topic"} value={topic} onChange={(e) => setTopic(e.target.value)}>
            <option value="">{lt ? "Visos temos" : "All topics"}</option>
            {topics
              .filter(([re]) => data.passages.some((p) => re.test(p.text)))
              .map((k) => (
                <option key={k[1]} value={k[1]}>
                  {k[lt ? 1 : 2]}
                </option>
              ))}
          </select>
        )}
      </div>
      {tab === "promises" ? (
        <>
          <p className="fine">
            {lt
              ? "Programos ištraukos pateiktos originalo tvarka. Pagal temos žodžius rasti balsavimai neįrodo, kad pažadas įvykdytas arba sulaužytas."
              : "Programme excerpts in original order. Topic keywords identify related votes, not whether promises were kept or broken."}{" "}
            <a href={pdf} target="_blank" rel="noreferrer">
              VRK · {data.page} {lt ? "psl." : "p."} ↗
            </a>
          </p>
          {passages.map((p) => {
            const keys = p.keys.filter((k) => !topic || k[1] === topic);
            const seen = new Set<number>();
            const related: Vote[] = [];
            for (const [, key] of keys) {
              for (const v of votesByTopic.get(key) ?? []) {
                if (!seen.has(v[0])) {
                  seen.add(v[0]);
                  related.push(v);
                }
              }
            }
            const pension =
              (party.id === 3 || party.id === 11) && /pensijų pakop/i.test(p.text)
                ? related.find((row) => row[0] === -56334 && row[6] === "XVP-374(3)")
                : undefined;
            return (
              <details key={p.i}>
                <summary>
                  <span className="kicker">
                    {String(p.i + 1).padStart(2, "0")} ·{" "}
                    {keys.map((k) => k[lt ? 1 : 2]).join(" / ") || (lt ? "Programa" : "Programme")}
                  </span>
                  <span className="excerpt" lang="lt">
                    {p.heading && <b>{p.heading} </b>}
                    {p.text}
                  </span>
                  <span className="status">
                    {related.length
                      ? (lt ? "Balsavimai šia tema" : "Votes on this topic") + " · " + related.length
                      : lt
                        ? "Susijusių balsavimų nerasta"
                        : "No matching votes"}{" "}
                    ↓
                  </span>
                </summary>
                <a href={pdf} target="_blank" rel="noreferrer">
                  {lt ? "Atverti programos puslapį" : "Open programme page"} ↗
                </a>
                {pension && (
                  <section className="mt-4 rounded-xl bg-[#f3f5ef] p-4">
                    <h3 className="mb-2 font-semibold">
                      {lt ? "Pasitraukimas iš II pakopos" : "Leaving the second pension pillar"}
                    </h3>
                    <p>
                      {lt
                        ? "Seimas pritarė projektui XVP-374(3). Jo 32 straipsnio 3 dalyje numatyta, kad sąlygas atitinkantys dalyviai iki 2027 m. gruodžio 31 d. gali prašyti nutraukti kaupimą. Dalis lėšų pervedama „Sodrai“, todėl tai nereiškia visos sumos išmokėjimo dalyviui."
                        : "Parliament approved bill XVP-374(3). Article 32(3) allows eligible participants to request withdrawal by 31 December 2027. Part of the funds goes to the social insurance fund, so this does not mean a full cash payout."}
                    </p>
                    <VoteRows rows={[pension]} data={data} party={party} />
                  </section>
                )}
                {related.length > 0 && (
                  <VoteRows rows={related.filter((v) => v !== pension)} data={data} party={party} />
                )}
              </details>
            );
          })}
        </>
      ) : tab === "votes" ? (
        <VoteRows
          rows={selected.slice(0, limit)}
          data={data}
          party={party}
          total={selected.length}
          more={() => setLimit(limit + 20)}
        />
      ) : (
        members.map((m) => (
          <a className="mp-row" href={`?mp=${m.id}`} key={m.id}>
            <MpPortrait id={m.id} name={m.name} />
            <span>
              <b>{m.name}</b>
              <small>
                {m.start} — {m.end ?? "…"}
              </small>
            </span>
            <span>
              {percent(m.listed ? m.voted / m.listed : null, t)}
              <small>
                {m.voted} / {m.listed}
              </small>
            </span>
          </a>
        ))
      )}
      {!(tab === "promises" ? passages : tab === "votes" ? selected : members).length && (
        <p>{lt ? "Įrašų nerasta" : "No matching records"}</p>
      )}
    </>
  );
}

function VoteRows({
  rows,
  data,
  party,
  total,
  more,
}: {
  rows: Vote[];
  data: Data;
  party: Party;
  total?: number;
  more?: () => void;
}) {
  const { lang, t } = useLang(),
    lt = lang === "lt";
  const [limit, setLimit] = useState(4);
  const visible = more ? rows : rows.slice(0, limit);
  return (
    <div>
      {visible.map(([id, date, title, motion, result, url, bill]) => {
        const counts = data.counts[id];
        return (
          <article key={id}>
            <small>
              {date} · {result ?? "—"}
            </small>
            <a className="subject" href={`?v=${id}`}>
              {title ?? t.record.noSubject} ↗
            </a>
            {motion && motion !== title && <p>{motion}</p>}
            {counts && (
              <a
                className="tally"
                href={"?" + new URLSearchParams({ party: party.name, basis: "nomination", vote: String(id) })}
              >
                {counts.map((n, i) =>
                  n ? (
                    <span key={i}>
                      {t.choices[choices[i]]} <b>{n}</b>
                    </span>
                  ) : null,
                )}{" "}
                →
              </a>
            )}
            {url && /^https?:\/\//.test(url) && (
              <a target="_blank" rel="noreferrer" href={url}>
                {lt ? "Projektas" : "Bill"} {bill} ↗
              </a>
            )}
          </article>
        );
      })}
      {visible.length < (total ?? rows.length) && (
        <button className="expand" onClick={more ?? (() => setLimit(limit + 10))}>
          {lt ? "Daugiau balsavimų" : "More votes"} · {(total ?? rows.length) - visible.length}
        </button>
      )}
    </div>
  );
}
