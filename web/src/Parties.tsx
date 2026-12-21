import { useEffect, useMemo, useState } from "react";
import SiteHeader from "./SiteHeader";
import { useLang } from "./i18n";
import PartyRecord, { recordTabs } from "./PartyRecord";
import Promises from "./Promises";
import Projects from "./Projects";
import { happened, happenedOnce } from "./track";
import "./parties.css";

type Party = { id: number; name: string; size: number; serving: number };
type Data = {
  page: number;
  slogan: string;
  passages: { heading: string | null; text: string }[];
  members: {
    id: number;
    name: string;
    start: string;
    end: string | null;
    voted: number;
    listed: number;
  }[];
  counts: Record<number, number[]>;
};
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
  const [state, set] = useState<{ key: string; value?: T; failed?: boolean }>({
    key: "",
  });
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
export function ProfileLink({ name, vote }: { name: string; vote?: number }) {
  const { lang } = useLang();
  const { value } = useData<Party[]>("index");
  const party = value?.find((p) => canonical(p.name) === canonical(name));
  return (
    <a
      className="mb-6 inline-block rounded-xl bg-[#00765c] px-4 py-2 text-sm font-medium text-white"
      href={party ? `?list=${party.id}${vote ? `&from=${vote}` : ""}` : "?list="}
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
        {index.failed || data.failed ? (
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
        ) : !data.value ? (
          <p>{t.record.loading}</p>
        ) : (
          <Profile party={party} data={data.value} />
        )}
      </main>
    </div>
  );
}

function Profile({ party, data }: { party: Party; data: Data }) {
  const { lang } = useLang(),
    lt = lang === "lt";
  const params = new URLSearchParams(location.search);
  const tabs = [
    ["promises", lt ? "Pažadų stebėsena" : "Promise tracker"],
    ...(party.size ? [...recordTabs(lt), ["projects", lt ? "Projektai" : "Projects"]] : []),
  ];
  const asked = params.get("tab");
  const [tab, setTab] = useState(tabs.some(([key]) => key === asked) ? asked! : "promises");
  const from = Number(params.get("from")) || undefined;
  const [q, setQ] = useState("");
  const [topic, setTopic] = useState("");
  const search = fold(q);
  const taggedPassages = useMemo(
    () =>
      data.passages.map((p, i) => ({
        ...p,
        i,
        keys: topics.filter(([re]) => re.test(p.text)),
      })),
    [data.passages],
  );
  const passages = useMemo(
    () =>
      taggedPassages.filter(
        (p) =>
          fold(p.text + " " + (p.heading ?? "")).includes(search) && (!topic || p.keys.some((k) => k[1] === topic)),
      ),
    [taggedPassages, search, topic],
  );
  return (
    <>
      {from && (
        <a className="back" href={`?v=${from}`}>
          ← {lt ? "Grįžti į balsavimą" : "Back to vote"}
        </a>
      )}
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
        {lt
          ? "Rodomi 2024 m. šio sąrašo iškeltų Seimo narių balsai, nepriklausomai nuo vėlesnės frakcijos ar narystės."
          : "Votes by MPs nominated on this electoral list in 2024, regardless of later group or party membership."}
      </p>
      {!party.size && (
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
              happened("action", `tab_${key}`);
              setQ("");
              setTopic("");
              history.replaceState(null, "", `?list=${party.id}&tab=${key}${from ? `&from=${from}` : ""}`);
            }}
          >
            {label}
          </button>
        ))}
      </nav>
      {(tab === "promises" || tab === "projects") && (
        <div className="filters">
          <input
            type="search"
            aria-label={lt ? "Paieška" : "Search"}
            placeholder={lt ? "Ieškoti…" : "Search…"}
            value={q}
            onChange={(e) => {
              happenedOnce("action", "filtered");
              setQ(e.target.value);
            }}
          />
          {tab === "promises" && (
            <select aria-label={lt ? "Tema" : "Topic"} value={topic} onChange={(e) => {
                happenedOnce("action", "filtered");
                setTopic(e.target.value);
              }}>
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
      )}
      {tab === "promises" ? (
        <Promises
          key={party.id}
          id={party.id}
          page={data.page}
          passages={passages.map((p) => ({ ...p, topics: p.keys.map((k) => k[lt ? 1 : 2]) }))}
        />
      ) : tab === "projects" ? (
        <Projects party={party.name} q={q} />
      ) : (
        <PartyRecord key={tab} view={tab} party={party.name} />
      )}
      {tab === "promises" && !passages.length && <p>{lt ? "Įrašų nerasta" : "No matching records"}</p>}
    </>
  );
}
