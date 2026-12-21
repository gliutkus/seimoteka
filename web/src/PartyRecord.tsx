// What the record shows of the MPs a party nominated: their votes across the
// term, where they differed, each MP's activity, and mandates and parliamentary
// groups. Live from api/parties.py. Every total opens the records behind it, and
// the address keeps the filters, so a view can be linked to and returned to.
import { Fragment, type ReactNode, useEffect, useRef, useState } from "react";
import { getVote, type VoteView } from "./api/client";
import {
  type Activity,
  apiUrl,
  type Coverage,
  load,
  type Mandate,
  type Pair,
  type Pairs,
  type MembersProjects,
  type PartyActivity,
  type PartyHistory,
  type PartyVoting,
  type Post,
  type Query,
  type RollCall,
  type Turn,
} from "./api/party";
import { election2024 } from "./election2024";
import { useLang } from "./i18n";
import { CHOICE_COLORS, percent } from "./mp";
import Projects from "./Projects";
import { happenedOnce } from "./track";
import "./partyRecord.css";

// The order choices are always shown in: never by size, so that no group reads
// as the party's position.
const CHOICES = ["uz", "pries", "susilaike", "a", "b", "nebalsavo"] as const;
// Fewer shared votes than this are marked as a small sample.
const SMALL = 30;
const PAGE = 20;
const FILTERS = ["since", "until", "q", "stage"];
const SELECTION = ["pattern", "kind", "choice", "who", "with", "pair"];

export const recordTabs = (lt: boolean): [string, string][] => [
  ["votes", lt ? "Balsavimai" : "Voting"],
  ["differences", lt ? "Kur balsai skyrėsi" : "Where members differed"],
  ["members", lt ? "Narių veikla" : "MP activity"],
  ["mandates", lt ? "Mandatai ir frakcijos" : "Mandates and groups"],
];

/** Lithuanian or English, whichever is shown. */
function useWords() {
  const { lang, t } = useLang();
  return {
    t,
    say: (lt: string, en: string) => (lang === "lt" ? lt : en),
    num: (n: number) => n.toLocaleString(t.locale),
  };
}

function useLoad<T>(url: string | null) {
  const [state, setState] = useState<{
    url: string | null;
    value?: T;
    failed?: boolean;
  }>({ url: null });
  useEffect(() => {
    if (!url) return;
    const controller = new AbortController();
    load<T>(url, controller.signal).then(
      (value) => setState({ url, value }),
      () => {
        if (!controller.signal.aborted) setState({ url, failed: true });
      },
    );
    return () => controller.abort();
  }, [url]);
  // An answer to an earlier question is never shown under the present one.
  return state.url === url ? state : { value: undefined, failed: false };
}

/** A list read a page at a time, until every record of its total is shown. */
function usePages<T>(path: string, query: Query, size: number) {
  const key = apiUrl(path, { ...query, limit: size });
  const first = useLoad<{ total: number; items: T[] }>(key);
  const [more, setMore] = useState<{
    key: string;
    items: T[];
    state?: "loading" | "failed";
  }>({ key, items: [] });
  const extra = more.key === key ? more : { key, items: [] as T[], state: undefined };
  const items = [...(first.value?.items ?? []), ...extra.items];
  const next = () => {
    setMore({ ...extra, state: "loading" });
    load<{ items: T[] }>(apiUrl(path, { ...query, limit: size, offset: items.length })).then(
      (page) => setMore((now) => (now.key === key ? { key, items: [...now.items, ...page.items] } : now)),
      () => setMore((now) => (now.key === key ? { ...now, state: "failed" } : now)),
    );
  };
  return {
    total: first.value?.total,
    items,
    failed: first.failed,
    state: extra.state,
    next,
  };
}

/** Under a list: the button for its next page, and a failure to read it. */
function MoreButton({ list, label }: { list: ReturnType<typeof usePages>; label: string }) {
  const { num } = useWords();
  const left = (list.total ?? 0) - list.items.length;
  return (
    <>
      {list.state === "failed" && <Status failed />}
      {left > 0 && (
        <button className="expand" disabled={list.state === "loading"} onClick={list.next}>
          {label} · {num(left)}
        </button>
      )}
    </>
  );
}

type Changes = Record<string, string | null>;

function changed(changes: Changes) {
  const params = new URLSearchParams(location.search);
  for (const [key, value] of Object.entries(changes)) value ? params.set(key, value) : params.delete(key);
  return params;
}

function useAddress() {
  const [params, setParams] = useState(() => new URLSearchParams(location.search));
  const change = (changes: Changes) => {
    const next = changed(changes);
    history.replaceState(null, "", `?${next}`);
    setParams(next);
  };
  return { params, change };
}
type Address = ReturnType<typeof useAddress>;

const only = (params: URLSearchParams, keys: string[]): Query =>
  Object.fromEntries(keys.map((key) => [key, params.get(key)]));
/** Exactly this selection of roll calls, with nothing left from the last one. */
const select = (selection: Changes): Changes => ({
  ...Object.fromEntries(SELECTION.map((key) => [key, null])),
  ...selection,
});

/** The end of something still open on the roster, which is older than today. */
function useOngoing() {
  const { say } = useWords();
  return (at: string | null) =>
    at ? say(`tęsėsi ${at}`, `ongoing on ${at}`) : say("pabaiga nenurodyta", "no end recorded");
}

function Status({ failed }: { failed?: boolean }) {
  const { t } = useWords();
  return failed ? <p role="alert">{t.record.failed}</p> : <p role="status">{t.record.loading}</p>;
}

/** A figure that opens the roll calls behind it. */
function Total({ to, address, children }: { to: Changes; address: Address; children: ReactNode }) {
  return (
    <a
      href={`?${changed(select(to))}`}
      onClick={(event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey) return;
        event.preventDefault();
        address.change({ show: null, ...select(to) });
        // After the list for this selection has been put on the page.
        requestAnimationFrame(() => document.getElementById("roll-calls")?.scrollIntoView({ block: "start" }));
      }}
    >
      {children}
    </a>
  );
}

function CoverageNote({ coverage }: { coverage: Coverage }) {
  const { say } = useWords();
  const names = coverage.not_on_roster ?? [];
  return (
    <p className="fine">
      {say("Balsavimai iki", "Votes through")} {coverage.votes_through ?? "–"}.{" "}
      {coverage.roster_at && (
        <>
          {say(
            `Seimo narių sąrašas, mandatai, frakcijos ir pareigos – ${coverage.roster_at}; vėlesni pokyčiai nežinomi.`,
            `The list of MPs, mandates, groups and posts is of ${coverage.roster_at}; later changes are not known.`,
          )}{" "}
        </>
      )}
      {names.length > 0 &&
        say(
          `Vėliau balsavo ir sąraše nesantys: ${names.join(", ")}. Kas juos iškėlė, duomenyse nenurodyta, todėl jie neįskaityti į jokią partiją.`,
          `MPs missing from that list have voted since: ${names.join(", ")}. The data does not say who nominated them, so no party's figures include them.`,
        )}
    </p>
  );
}

function FilterBar({ address, stages }: { address: Address; stages?: PartyVoting["stages"] }) {
  const { say, num } = useWords();
  const { params } = address;
  const change: Address["change"] = (...args) => {
    happenedOnce("action", "filtered");
    address.change(...args);
  };
  const [q, setQ] = useState(params.get("q") ?? "");
  const latest = useRef(change);
  latest.current = change;
  useEffect(() => {
    if (q === (new URLSearchParams(location.search).get("q") ?? "")) return;
    const timer = setTimeout(() => latest.current({ q: q || null }), 350);
    return () => clearTimeout(timer);
  }, [q]);
  const stage = params.get("stage") ?? "";
  const any = FILTERS.some((key) => params.get(key));
  return (
    <div className="filters record-filters">
      <input
        type="search"
        maxLength={100}
        value={q}
        onChange={(event) => setQ(event.target.value)}
        aria-label={say("Klausimas arba projekto numeris", "Subject or bill number")}
        placeholder={say("Klausimas arba projekto numeris", "Subject or bill number")}
      />
      <select
        aria-label={say("Stadija", "Stage")}
        value={stage}
        onChange={(event) => change({ stage: event.target.value || null })}
      >
        <option value="">{say("Visos stadijos", "All stages")}</option>
        {(stages ?? (stage ? [{ stage, votes: 0 }] : [])).map((s) => (
          <option key={s.stage} value={s.stage}>
            {s.stage === "none" ? say("Stadija nenurodyta", "Stage not recorded") : s.stage}
            {s.votes > 0 && ` (${num(s.votes)})`}
          </option>
        ))}
      </select>
      {(["since", "until"] as const).map((key) => (
        <label key={key}>
          {key === "since" ? say("Nuo", "From") : say("Iki", "To")}
          <input
            type="date"
            value={params.get(key) ?? ""}
            onChange={(event) => change({ [key]: event.target.value || null })}
          />
        </label>
      ))}
      {any && (
        <button
          className="expand"
          onClick={() => {
            setQ("");
            change(Object.fromEntries(FILTERS.map((key) => [key, null])));
          }}
        >
          {say("Valyti", "Clear")}
        </button>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ roll calls

/** Who chose what in one vote, by choice in a fixed order. */
function EachMember({ vote, party }: { vote: number; party: string }) {
  const { t, num } = useWords();
  const [state, setState] = useState<{ value?: VoteView; failed?: boolean }>({});
  useEffect(() => {
    let live = true;
    getVote(vote).then(
      (value) => live && setState({ value }),
      () => live && setState({ failed: true }),
    );
    return () => {
      live = false;
    };
  }, [vote]);
  if (!state.value) return <Status failed={state.failed} />;
  const members = state.value.members.filter((m) => m.nominated_by === party);
  return (
    <dl className="each-member">
      {CHOICES.map((choice) => {
        const chose = members.filter((m) => m.choice === choice);
        return (
          chose.length > 0 && (
            <div key={choice}>
              <dt>
                <i style={{ background: CHOICE_COLORS[choice] }} />
                {t.choices[choice]} · {num(chose.length)}
              </dt>
              <dd>
                {chose.map((m, i) => (
                  <Fragment key={m.mp_id}>
                    {i > 0 && ", "}
                    <a href={`?mp=${m.mp_id}`}>{m.name}</a>
                  </Fragment>
                ))}
              </dd>
            </div>
          )
        );
      })}
    </dl>
  );
}

function RollCallRow({ vote: v, party, names }: { vote: RollCall; party: string; names: (string | undefined)[] }) {
  const { t, say, num } = useWords();
  const [open, setOpen] = useState(false);
  const pattern = {
    unanimous: say("Balsavusieji pasirinko vienodai", "All who voted chose the same"),
    split: say("Pasirinkimai skyrėsi", "Choices differed"),
    few: say("Mažiau nei du balsai: nelyginama", "Fewer than two votes: not compared"),
  }[v.pattern];
  return (
    <article>
      <small>
        {[
          v.date,
          v.stage ?? say("stadija nenurodyta", "stage not recorded"),
          v.kind === "alternative" && say("formuluotė A prieš formuluotę B", "wording A against wording B"),
          v.result,
        ]
          .filter(Boolean)
          .join(" · ")}
      </small>
      <a className="subject" href={`?v=${v.vote_id}`}>
        {v.subject ?? t.record.noSubject}
      </a>
      {v.formulation && v.formulation !== v.subject && <p>{v.formulation}</p>}
      {v.formulation_a && <p>A: {v.formulation_a}</p>}
      {v.formulation_b && <p>B: {v.formulation_b}</p>}
      {names.map((name, i) => {
        const choice = i ? v.other_choice : v.mp_choice;
        return (
          name && (
            <p key={name}>
              <b>{name}</b>: {choice ? t.choices[choice] : say("įraše nenurodyta", "not listed in the record")}
            </p>
          )
        );
      })}
      <div className="tally">
        {CHOICES.map((choice) =>
          v.choices[choice] ? (
            <span key={choice}>
              {t.choices[choice]} <b>{num(v.choices[choice])}</b>
            </span>
          ) : null,
        )}
        {v.unlisted > 0 && (
          <span className="gap">
            {say("įraše nenurodyta", "not listed")} <b>{num(v.unlisted)}</b>
          </span>
        )}
      </div>
      <small>
        {pattern}
        {v.tied && ` · ${say("lygiosios tarp dažniausių pasirinkimų", "tie between the most common choices")}`} ·{" "}
        {say(`balsavo ${num(v.cast)} iš ${num(v.listed)} įrašytų`, `${num(v.cast)} of ${num(v.listed)} listed voted`)}
      </small>
      <div className="row-links">
        <button aria-expanded={open} onClick={() => setOpen(!open)}>
          {say("Kaip balsavo kiekvienas", "How each MP voted")} {open ? "−" : "+"}
        </button>
        <a href={v.source} target="_blank" rel="noreferrer">
          {say("Seimo įrašas", "Seimas record")} ↗
        </a>
      </div>
      {open && <EachMember vote={v.vote_id} party={party} />}
    </article>
  );
}

function RollCallList({ query, party, names = [] }: { query: Query; party: string; names?: (string | undefined)[] }) {
  const { say, num } = useWords();
  const list = usePages<RollCall>("party/votes", { ...query, party }, PAGE);
  if (list.total === undefined) return <Status failed={list.failed} />;
  return (
    <>
      <p role="status" className="fine">
        {say("Balsavimų rasta:", "Votes found:")} <b>{num(list.total)}</b>
      </p>
      {list.items.map((v) => (
        <RollCallRow key={v.vote_id} vote={v} party={party} names={names} />
      ))}
      <MoreButton list={list} label={say("Daugiau balsavimų", "More votes")} />
    </>
  );
}

/** The roll calls the address selects, with the selection said in words. */
function Selected({
  party,
  address,
  people,
  start,
}: {
  party: string;
  address: Address;
  people?: Pairs["members"];
  start: Changes;
}) {
  const { t, say } = useWords();
  const { params, change } = address;
  const name = (key: string) => people?.find((m) => m.mp_id === Number(params.get(key)))?.name;
  const patterns: Record<string, string> = {
    unanimous: say("balsavusieji pasirinko vienodai", "all who voted chose the same"),
    split: say("pasirinkimai skyrėsi", "choices differed"),
    compared: say("balsavo bent du", "at least two voted"),
    few: say("balsavo mažiau nei du", "fewer than two voted"),
    tied: say("lygiosios", "ties"),
  };
  const kinds: Record<string, string> = {
    standard: say("už ar prieš", "for or against"),
    alternative: say("A ar B", "A or B"),
    unknown: say("balsavimo rūšis nenurodyta", "kind of vote not recorded"),
  };
  const choices: Record<string, string> = {
    ...t.choices,
    listed: say("įrašyti", "listed"),
    cast: say("balsavo", "voted"),
    unlisted: say("įraše nenurodyti", "not listed in the record"),
  };
  const pairs: Record<string, string> = {
    both: say("balsavo abu", "both voted"),
    same: say("pasirinko vienodai", "chose the same"),
    different: say("pasirinko skirtingai", "chose differently"),
    one: say("balsavo tik vienas", "only one voted"),
  };
  const chosen = SELECTION.some((key) => params.get(key));
  const of = (words: Record<string, string>, key: string) => words[params.get(key) ?? ""];
  const said = [
    [name("who"), name("with")].filter(Boolean).join(" – "),
    of(pairs, "pair"),
    of(patterns, "pattern"),
    of(kinds, "kind"),
    of(choices, "choice"),
  ].filter(Boolean);
  const selection = chosen ? only(params, SELECTION) : start;
  return (
    <section id="roll-calls">
      <h2>{say("Balsavimai", "Roll calls")}</h2>
      {chosen && (
        <p className="selection">
          {said.join(" · ")} <button onClick={() => change(select({}))}>{say("Rodyti visus", "Show all")}</button>
        </p>
      )}
      <RollCallList
        party={party}
        names={[name("who"), name("with")]}
        query={{
          ...only(params, FILTERS),
          pattern: selection.pattern,
          kind: selection.kind,
          choice: selection.choice,
          pair: selection.pair,
          mp: selection.who,
          other: selection.with,
        }}
      />
    </section>
  );
}

// ---------------------------------------------------------------------- voting

function Voting({ party }: { party: string }) {
  const { t, say, num } = useWords();
  const address = useAddress();
  const { value: v, failed } = useLoad<PartyVoting>(
    apiUrl("party/voting", { ...only(address.params, FILTERS), party }),
  );
  // The stages stay in the menu while other figures load.
  const [stages, setStages] = useState<PartyVoting["stages"]>();
  useEffect(() => {
    if (v) setStages(v.stages);
  }, [v]);
  const kindNames = {
    standard: say("Balsavimai už ar prieš", "Votes for or against"),
    alternative: say("Balsavimai dėl formuluočių A ir B", "Votes between wordings A and B"),
    unknown: say("Balsavimo rūšis įraše nenurodyta", "Kind of vote not recorded"),
  };
  const share = (n: number, of: number) => percent(of ? n / of : null, t);
  return (
    <>
      <FilterBar address={address} stages={stages} />
      {!v ? (
        <Status failed={failed} />
      ) : !v.votes ? (
        <p role="status">{say("Pagal šiuos filtrus balsavimų nerasta.", "No votes match these filters.")}</p>
      ) : (
        <>
          <div className="metrics">
            {(
              [
                [
                  v.cast,
                  v.listed,
                  { choice: "cast" },
                  say("Dalyvavimas", "Participation"),
                  say("balsų iš įrašų", "votes of entries"),
                ],
                [
                  v.unanimous,
                  v.compared,
                  { pattern: "unanimous" },
                  say("Balsavo vienodai", "Unanimous"),
                  say("balsavimų", "votes"),
                ],
                [v.split, v.compared, { pattern: "split" }, say("Balsai skyrėsi", "Split"), say("balsavimų", "votes")],
              ] as const
            ).map(([n, of, to, label, unit]) => (
              <Total key={label} to={to} address={address}>
                <strong>{share(n, of)}</strong>
                {label}
                <small>
                  {num(n)} / {num(of)} {unit}
                </small>
              </Total>
            ))}
          </div>
          <p className="fine">
            {say(
              "Vienodumas skaičiuojamas tik balsavimuose, kuriuose balsavo bent du šios partijos iškelti nariai. Susilaikymas yra pasirinkimas. „Nebalsavo“ į vienodumą neįskaitoma ir nereiškia, kad narys nedalyvavo posėdyje.",
              "Agreement is measured only in votes where at least two MPs nominated by this party voted. Abstaining is a choice. “Did not vote” is left out of agreement, and does not mean the MP was absent.",
            )}
          </p>
          <h2>{say("Pasirinkimai", "Choices")}</h2>
          {v.kinds.map((kind) => {
            const keys =
              kind.kind === "alternative"
                ? (["a", "b", "susilaike"] as const)
                : (["uz", "pries", "susilaike"] as const);
            const cast = keys.reduce((sum, key) => sum + kind[key], 0);
            return (
              <section className="choices" key={kind.kind}>
                <h3>
                  <Total to={{ kind: kind.kind }} address={address}>
                    {kindNames[kind.kind]} · {num(kind.votes)}
                  </Total>
                </h3>
                {keys.map((key) => {
                  const n = kind[key];
                  return (
                    <Total key={key} to={{ kind: kind.kind, choice: key }} address={address}>
                      <span>{t.choices[key]}</span>
                      <i>
                        <b
                          style={{
                            width: `${cast ? (100 * n) / cast : 0}%`,
                            background: CHOICE_COLORS[key],
                          }}
                        />
                      </i>
                      <span>
                        {num(n)} · {share(n, cast)}
                      </span>
                    </Total>
                  );
                })}
              </section>
            );
          })}
          <h2>{say("Neįskaityta į vienodumą", "Left out of agreement")}</h2>
          <ul className="left-out">
            <li>
              <Total to={{ choice: "nebalsavo" }} address={address}>
                {num(v.nebalsavo)}
              </Total>{" "}
              {say(
                `įrašų „nebalsavo“ (${share(v.nebalsavo, v.listed)} visų įrašų)`,
                `entries “did not vote” (${share(v.nebalsavo, v.listed)} of all entries)`,
              )}
            </li>
            <li>
              <Total to={{ pattern: "few" }} address={address}>
                {num(v.few)}
              </Total>{" "}
              {say("balsavimų, kuriuose balsavo mažiau nei du", "votes in which fewer than two voted")}
            </li>
            <li>
              <Total to={{ choice: "unlisted" }} address={address}>
                {num(v.unlisted)}
              </Total>{" "}
              {say(
                "kartų įrašas nenurodo tuo metu mandatą turėjusio nario: tai duomenų spraga, ne „nebalsavo“",
                "times the record leaves out an MP who held a mandate that day: a gap in the data, not “did not vote”",
              )}
            </li>
          </ul>
          <CoverageNote coverage={v.coverage} />
          <Selected party={party} address={address} start={{}} />
        </>
      )}
    </>
  );
}

// ----------------------------------------------------------------- differences

function Differences({ party }: { party: string }) {
  const { t, say, num } = useWords();
  const address = useAddress();
  const filters = { ...only(address.params, FILTERS), party };
  const { value: v, failed } = useLoad<PartyVoting>(apiUrl("party/voting", filters));
  const pairs = useLoad<Pairs>(apiUrl("party/pairs", filters));
  const [stages, setStages] = useState<PartyVoting["stages"]>();
  useEffect(() => {
    if (v) setStages(v.stages);
  }, [v]);
  const showPairs = address.params.get("show") === "pairs";
  return (
    <>
      <FilterBar address={address} stages={stages} />
      <div className="switch">
        {[
          [false, say("Balsavimai, kuriuose balsai skyrėsi", "Votes that split the party's MPs")],
          [true, say("Narių porų sutapimas", "How often pairs agreed")],
        ].map(([on, label]) => (
          <button
            key={String(on)}
            aria-pressed={showPairs === on}
            onClick={() => address.change({ show: on ? "pairs" : null, ...select({}) })}
          >
            {label}
          </button>
        ))}
      </div>
      {showPairs ? (
        pairs.value ? (
          <PairTable data={pairs.value} address={address} />
        ) : (
          <Status failed={pairs.failed} />
        )
      ) : !v ? (
        <Status failed={failed} />
      ) : (
        <>
          <p>
            {say("Pasirinkimai skyrėsi", "Choices differed in")}{" "}
            <Total to={{ pattern: "split" }} address={address}>
              {num(v.split)}
            </Total>{" "}
            {say("iš", "of")}{" "}
            <Total to={{ pattern: "compared" }} address={address}>
              {num(v.compared)}
            </Total>{" "}
            {say("balsavimų, kuriuose balsavo bent du nariai", "votes in which at least two MPs voted")} (
            {percent(v.compared ? v.split / v.compared : null, t)}).{" "}
            {say("Lygiosios tarp dažniausių pasirinkimų:", "Ties between the most common choices:")}{" "}
            <Total to={{ pattern: "tied" }} address={address}>
              {num(v.tied)}
            </Total>
            .
          </p>
          <p className="fine">
            {say(
              "Rodoma, kaip balsavo šios partijos iškelti nariai. Dažniausias pasirinkimas nėra oficiali partijos pozicija: įrašas tokios pozicijos nenurodo.",
              "This shows how the MPs this party nominated voted. The most common choice is not an official party position: the record states none.",
            )}
          </p>
          {v.compared > 0 && v.compared < SMALL && (
            <p className="fine">
              <span className="gap">{say("Maža imtis", "Small sample")}</span>
            </p>
          )}
          <CoverageNote coverage={v.coverage} />
          <Selected party={party} address={address} people={pairs.value?.members} start={{ pattern: "split" }} />
        </>
      )}
    </>
  );
}

function PairTable({ data, address }: { data: Pairs; address: Address }) {
  const { t, say, num } = useWords();
  const [who, setWho] = useState("");
  const [sort, setSort] = useState("name");
  const [limit, setLimit] = useState(PAGE);
  if (data.members.length < 2)
    return (
      <p>{say("Iškeltas vienas Seimo narys, todėl porų nėra.", "Only one MP was nominated, so there are no pairs.")}</p>
    );
  const order = new Map(data.members.map((m, i) => [m.mp_id, i]));
  const name = (id: number) => data.members[order.get(id)!].name;
  const rows = data.pairs
    .filter((p) => !who || p.mp === Number(who) || p.other === Number(who))
    // Alphabetical inside a pair too, except that the chosen MP comes first.
    .map((p) => {
      const turn = who ? p.other === Number(who) : order.get(p.mp)! > order.get(p.other)!;
      return turn ? { ...p, mp: p.other, other: p.mp } : p;
    });
  const rate = (p: Pair) => p.same / p.both_voted;
  const byName = (a: Pair, b: Pair) => order.get(a.mp)! - order.get(b.mp)! || order.get(a.other)! - order.get(b.other)!;
  rows.sort((a, b) => {
    if (sort === "name") return byName(a, b);
    if (sort === "both") return b.both_voted - a.both_voted || byName(a, b);
    // A pair that never both voted has no share: last either way.
    if (!a.both_voted || !b.both_voted) return Number(!a.both_voted) - Number(!b.both_voted) || byName(a, b);
    return (sort === "high" ? rate(b) - rate(a) : rate(a) - rate(b)) || byName(a, b);
  });
  return (
    <>
      <p className="fine">
        {say(
          `Sutapimas: kokioje dalyje balsavimų, kuriuose balsavo abu, jų pasirinkimas buvo tas pats. Susilaikymas yra pasirinkimas. Balsavimai, kuriuose balsavo tik vienas, neįskaitomi ir rodomi atskirai. Mažiau nei ${SMALL} bendrų balsavimų pažymėta kaip maža imtis. Didelį sutapimą lemia ir tai, kad daug balsavimų būna vieningi.`,
          `Agreement: the share of votes in which both voted where they made the same choice. Abstaining is a choice. Votes in which only one of them voted are left out and shown apart. Fewer than ${SMALL} shared votes are marked as a small sample. Many votes are unanimous, which itself makes agreement high.`,
        )}
      </p>
      <div className="filters">
        <select
          aria-label={say("Seimo narys", "MP")}
          value={who}
          onChange={(event) => {
            setWho(event.target.value);
            setLimit(PAGE);
          }}
        >
          <option value="">{say("Visi Seimo nariai", "All MPs")}</option>
          {data.members.map((m) => (
            <option key={m.mp_id} value={m.mp_id}>
              {m.name}
            </option>
          ))}
        </select>
        <select aria-label={say("Rikiuoti", "Sort")} value={sort} onChange={(event) => setSort(event.target.value)}>
          <option value="name">{say("Pagal pavardę", "By surname")}</option>
          <option value="high">{say("Sutapo dažniausiai", "Agreed most often")}</option>
          <option value="low">{say("Sutapo rečiausiai", "Agreed least often")}</option>
          <option value="both">{say("Daugiausia bendrų balsavimų", "Most shared votes")}</option>
        </select>
      </div>
      <Scroller label={say("Narių porų sutapimas", "How often pairs agreed")}>
        <thead>
          <tr>
            <th scope="col">{say("Pora", "Pair")}</th>
            <th scope="col">{say("Sutapimas", "Agreement")}</th>
            <th scope="col">{say("Vienodai / abu balsavo", "Same / both voted")}</th>
            <th scope="col">{say("Skirtingai", "Differently")}</th>
            <th scope="col">{say("Balsavo tik vienas", "Only one voted")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, limit).map((p) => {
            const to = (pair: string): Changes => ({
              who: String(p.mp),
              with: String(p.other),
              pair,
            });
            return (
              <tr key={`${p.mp} ${p.other}`}>
                <th scope="row">
                  {name(p.mp)} – {name(p.other)}
                </th>
                <td>
                  {p.both_voted ? percent(rate(p), t) : say("nėra ko lyginti", "nothing to compare")}
                  {p.both_voted > 0 && p.both_voted < SMALL && (
                    <span className="gap">{say("maža imtis", "small sample")}</span>
                  )}
                </td>
                <td>
                  <Total to={to("same")} address={address}>
                    {num(p.same)}
                  </Total>{" "}
                  /{" "}
                  <Total to={to("both")} address={address}>
                    {num(p.both_voted)}
                  </Total>
                </td>
                <td>
                  <Total to={to("different")} address={address}>
                    {num(p.both_voted - p.same)}
                  </Total>
                </td>
                <td>
                  <Total to={to("one")} address={address}>
                    {num(p.only_one)}
                  </Total>
                </td>
              </tr>
            );
          })}
        </tbody>
      </Scroller>
      {limit < rows.length && (
        <button className="expand" onClick={() => setLimit(limit + PAGE)}>
          {say("Daugiau porų", "More pairs")} · {num(rows.length - limit)}
        </button>
      )}
    </>
  );
}

/** A table wider than a phone scrolls inside its own frame. */
function Scroller({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="scroller" role="region" aria-label={label} tabIndex={0}>
      <table>{children}</table>
    </div>
  );
}

// -------------------------------------------------------------------- activity

type Measure = "votes" | "speeches" | "posts" | "projects";
const per10 = (m: Activity) => (m.speeches === null ? null : (10 * m.speeches) / m.transcripts);
const SORTS: Record<string, (m: Activity) => number | null> = {
  days: (m) => m.days,
  rate: (m) => (m.listed ? m.cast / m.listed : null),
  speeches: (m) => m.speeches,
  per10,
  committees: (m) => m.committees,
  commissions: (m) => m.commissions,
};

function Members({ party }: { party: string }) {
  const { t, say, num } = useWords();
  const { value, failed } = useLoad<PartyActivity>(apiUrl("party/activity", { party }));
  const projects = useLoad<MembersProjects>(apiUrl("projects/members", { party })).value;
  const signed = new Map(projects?.members.map((m) => [m.mp_id, m]));
  const [sort, setSort] = useState<{ by: string; down: boolean }>({
    by: "name",
    down: false,
  });
  const [open, setOpen] = useState<{ mp: number; measure: Measure } | null>(null);
  if (!value) return <Status failed={failed} />;
  const rows = [...value.members]; // already by surname
  if (sort.by === "name") {
    if (sort.down) rows.reverse();
  } else {
    const of =
      sort.by === "sole" || sort.by === "joint"
        ? (m: Activity) => signed.get(m.mp_id)?.[sort.by as "sole" | "joint"] ?? null
        : SORTS[sort.by];
    rows.sort((a, b) => {
      const [x, y] = [of(a), of(b)];
      // Without data a member is last either way: it is not a zero.
      if (x === null || y === null) return Number(x === null) - Number(y === null);
      return sort.down ? y - x : x - y;
    });
  }
  const heading = (by: string, label: string) => (
    <th scope="col" aria-sort={sort.by === by ? (sort.down ? "descending" : "ascending") : "none"}>
      <button onClick={() => setSort({ by, down: sort.by === by ? !sort.down : by !== "name" })}>
        {label} <span aria-hidden="true">{sort.by === by ? (sort.down ? "↓" : "↑") : "↕"}</span>
      </button>
    </th>
  );
  const none = <span className="gap">{say("nėra duomenų", "no data")}</span>;
  const decimal = (n: number) => n.toLocaleString(t.locale, { maximumFractionDigits: 1 });
  const cell = (m: Activity, measure: Measure, text: ReactNode) => {
    const on = open?.mp === m.mp_id && open.measure === measure;
    return (
      <button aria-expanded={on} onClick={() => setOpen(on ? null : { mp: m.mp_id, measure })}>
        {text}
      </button>
    );
  };
  const posts = (now: number, all: number) => (
    <>
      {num(all)} <small>{say(`nebaigta: ${num(now)}`, `open: ${num(now)}`)}</small>
    </>
  );
  return (
    <>
      <p className="fine">
        {say(
          "Kiekvienas narys vertinamas tik už savo mandato laiką. Paspauskite skaičių, kad matytumėte jo įrašus. Kalba – nepertraukta kalbėtojo pasisakymo dalis vienu darbotvarkės klausimu, įskaitant klausimus, replikas ir ministrų atsakymus; pirmininkavimas posėdžiui neįskaitomas. „Nebalsavo“ nereiškia, kad narys nedalyvavo posėdyje. Bendras balas neskaičiuojamas.",
          "Each MP is measured only over their own time in office. Select a figure to see its records. A speech is one uninterrupted turn under one agenda item, including questions, remarks and ministers' answers; chairing the sitting is left out. “Did not vote” does not mean absent. There is no combined score.",
        )}
      </p>
      <Scroller label={say("Narių veikla", "MP activity")}>
        <thead>
          <tr>
            {heading("name", say("Seimo narys", "MP"))}
            {heading("days", say("Dienų Seime", "Days in office"))}
            {heading("rate", say("Dalyvavo balsuojant", "Took part in votes"))}
            {heading("speeches", say("Kalbos", "Speeches"))}
            {heading("per10", say("Kalbų 10 posėdžių", "Speeches per 10 sittings"))}
            {heading("committees", say("Komitetai", "Committees"))}
            {heading("commissions", say("Komisijos", "Commissions"))}
            {heading("sole", say("Projektai, pateikti vieno", "Proposals submitted alone"))}
            {heading("joint", say("Projektai su kitais", "Co-sponsored proposals"))}
          </tr>
        </thead>
        <tbody>
          {rows.map((m) => (
            <Fragment key={m.mp_id}>
              <tr>
                <th scope="row">
                  <a href={`?mp=${m.mp_id}`}>{m.name}</a>
                  <small>
                    {m.date_from} – {m.date_to ?? "…"}
                  </small>
                </th>
                <td>{num(m.days)}</td>
                <td>
                  {cell(
                    m,
                    "votes",
                    m.listed ? (
                      <>
                        {percent(m.cast / m.listed, t)}{" "}
                        <small>
                          {num(m.cast)} / {num(m.listed)}
                        </small>
                      </>
                    ) : (
                      none
                    ),
                  )}
                  {m.unlisted > 0 && (
                    <span className="gap">
                      {say("įraše nenurodyta", "not listed")}: {num(m.unlisted)}
                    </span>
                  )}
                </td>
                <td>
                  {cell(m, "speeches", m.speeches === null ? none : num(m.speeches))}
                  {m.speeches_unmatched > 0 && (
                    <span className="gap">
                      {say("nepriskirta", "unattributed")}: {num(m.speeches_unmatched)}
                    </span>
                  )}
                  {m.days_untranscribed > 0 && (
                    <span className="gap">
                      {say("dienų be stenogramos", "days without a transcript")}: {num(m.days_untranscribed)}
                    </span>
                  )}
                </td>
                <td>
                  {per10(m) === null ? none : decimal(per10(m)!)}{" "}
                  <small>
                    {say("posėdžių", "sittings")}: {num(m.transcripts)}
                  </small>
                </td>
                <td>{cell(m, "posts", posts(m.committees_now, m.committees))}</td>
                <td>{cell(m, "posts", posts(m.commissions_now, m.commissions))}</td>
                {(["sole", "joint"] as const).map((key) => {
                  const own = signed.get(m.mp_id);
                  return <td key={key}>{own ? cell(m, "projects", num(own[key])) : none}</td>;
                })}
              </tr>
              {open?.mp === m.mp_id && (
                <tr className="records">
                  <td colSpan={9}>
                    <div>
                      <h3>{m.name}</h3>
                      {open.measure === "votes" ? (
                        <MemberVotes member={m} party={party} />
                      ) : open.measure === "speeches" ? (
                        <Speeches member={m} />
                      ) : open.measure === "projects" ? (
                        <Projects party={party} q="" mp={m.mp_id} />
                      ) : (
                        <Posts mp={m.mp_id} at={value.coverage.roster_at} />
                      )}
                    </div>
                  </td>
                </tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </Scroller>
      <p className="fine">
        {say("Stenogramos iki", "Transcripts through")} {value.coverage.transcripts_through ?? "–"}.{" "}
        {say(
          "„Nebaigta“: pareigos, kurių pabaigos sąraše nėra. ",
          "“Open”: posts for which the list has no end date. ",
        )}
        {say(
          "Nauji posėdžiai gali turėti negalutinį stenogramos variantą. „Nepriskirta“: stenogramoje nurodyta tik viena dvigubos pavardės dalis, todėl kalbos neįskaitytos.",
          "Recent sittings may have a draft transcript. “Unattributed”: the transcript prints one part of a double surname, so those speeches are not counted.",
        )}
      </p>
      {projects && (
        <p className="fine">
          {say(
            `Projektai skaičiuojami tik iš tekstų, kuriuose pateikėjas įvardytas: ${num(projects.coverage.named)} iš ${num(projects.coverage.with_text)} projektų su įkeltu tekstu. Todėl 0 reiškia, kad parašų šiuose tekstuose nerasta, o ne kad narys projektų neteikė. Su nariu nesusieta parašų: ${num(projects.coverage.unmatched_signatures)}. Ankstesnės kadencijos projektai ir parašai komiteto ar pareigų vardu į šiuos skaičius neįeina.`,
            `Proposals are counted only from texts that name a submitter: ${num(projects.coverage.named)} of ${num(projects.coverage.with_text)} with a loaded text. So 0 means no signature was found in those texts, not that the MP submitted nothing. Signatures not matched to an MP: ${num(projects.coverage.unmatched_signatures)}. Projects from an earlier term and signatures for a committee or an office are left out of these counts.`,
          )}
        </p>
      )}
      <CoverageNote coverage={value.coverage} />
    </>
  );
}

function MemberVotes({ member: m, party }: { member: Activity; party: string }) {
  const { t, say, num } = useWords();
  const [choice, setChoice] = useState(m.listed ? "cast" : "unlisted");
  const options: [string, string, number][] = [
    ["cast", say("balsavo", "voted"), m.cast],
    ["nebalsavo", t.choices.nebalsavo, m.listed - m.cast],
    ["unlisted", say("įraše nenurodyta", "not listed"), m.unlisted],
  ];
  return (
    <>
      <div className="switch">
        {options.map(([key, label, n]) => (
          <button key={key} aria-pressed={choice === key} onClick={() => setChoice(key)}>
            {label} · {num(n)}
          </button>
        ))}
      </div>
      <RollCallList party={party} query={{ mp: m.mp_id, choice }} names={[m.name]} />
    </>
  );
}

function Speeches({ member: m }: { member: Activity }) {
  const { say, num } = useWords();
  const [attributed, setAttributed] = useState(true);
  const list = usePages<Turn>(`mps/${m.mp_id}/speeches`, { attributed: attributed ? null : false }, PAGE);
  return (
    <>
      {m.speeches_unmatched > 0 && (
        <div className="switch">
          {[true, false].map((on) => (
            <button key={String(on)} aria-pressed={attributed === on} onClick={() => setAttributed(on)}>
              {on ? say("priskirtos", "attributed") : say("nepriskirtos", "unattributed")} ·{" "}
              {num(on ? (m.speeches ?? 0) : m.speeches_unmatched)}
            </button>
          ))}
        </div>
      )}
      {list.total === undefined ? (
        <Status failed={list.failed} />
      ) : (
        <>
          {list.total === 0 && (
            <p>
              {m.transcripts
                ? say(
                    `Kalbų nėra: peržiūrėta posėdžių stenogramų – ${num(m.transcripts)}.`,
                    `No speeches in the ${num(m.transcripts)} transcripts of sittings in this mandate.`,
                  )
                : say("Šio mandato laiko stenogramų nėra.", "There are no transcripts from this mandate.")}
            </p>
          )}
          {list.items.map((s, i) => (
            <article key={i}>
              <small>{s.date}</small>
              {s.section && <b>{s.section}</b>}
              <p>{s.excerpt}</p>
              {s.source && (
                <a href={s.source} target="_blank" rel="noreferrer">
                  {s.title ?? say("Stenograma", "Transcript")} ↗
                </a>
              )}
            </article>
          ))}
          <MoreButton list={list} label={say("Daugiau kalbų", "More speeches")} />
        </>
      )}
    </>
  );
}

function Posts({ mp, at }: { mp: number; at: string | null }) {
  const { say } = useWords();
  const ongoing = useOngoing();
  const { value, failed } = useLoad<Post[]>(apiUrl(`mps/${mp}/positions`));
  if (!value) return <Status failed={failed} />;
  if (!value.length) return <p>{say("Pareigų įraše nėra.", "The record has no posts.")}</p>;
  return (
    <ul className="stays">
      {value.map((p, i) => (
        <li key={i}>
          <b>{p.body}</b>, {p.role}
          <small>
            {p.date_from} – {p.date_to ?? ongoing(at)}
          </small>
        </li>
      ))}
    </ul>
  );
}

// -------------------------------------------------------------------- mandates

const dayAfter = (day: string, n: number) =>
  new Date(Date.parse(`${day}T00:00:00Z`) + n * 86_400_000).toISOString().slice(0, 10);

/** The stays in groups, and the parts of the mandate with none recorded. */
function withGaps(m: Mandate): { name: string | null; from: string; to: string | null }[] {
  const out: { name: string | null; from: string; to: string | null }[] = [];
  let next: string | null = m.date_from;
  for (const g of m.groups) {
    if (next && g.date_from > next) out.push({ name: null, from: next, to: dayAfter(g.date_from, -1) });
    out.push({ name: g.name, from: g.date_from, to: g.date_to });
    next = !next || !g.date_to ? null : dayAfter(g.date_to, 1) > next ? dayAfter(g.date_to, 1) : next;
  }
  if (next && (!m.date_to || next <= m.date_to)) out.push({ name: null, from: next, to: m.date_to ?? null });
  return out;
}

function Mandates({ party }: { party: string }) {
  const { say } = useWords();
  const ongoing = useOngoing();
  const { value, failed } = useLoad<PartyHistory>(apiUrl("party/history", { party }));
  if (!value) return <Status failed={failed} />;
  const at = value.coverage.roster_at;
  const changes = value.members
    .flatMap((m) => [
      ...(m.joined_later
        ? [
            {
              day: m.date_from,
              m,
              text: say("mandatas prasidėjo", "mandate began"),
            },
          ]
        : []),
      ...(m.date_to
        ? [
            {
              day: m.date_to,
              m,
              text: say("mandatas baigėsi", "mandate ended"),
            },
          ]
        : []),
    ])
    .sort((a, b) => a.day.localeCompare(b.day));
  return (
    <>
      <p className="notice">
        {say(
          "Tai mandatų ir Seimo frakcijų istorija, ne narystės partijoje istorija. Partijos narystės datų duomenų šaltiniuose nėra, o frakcija ar iškėlęs sąrašas jos neįrodo. Rodoma tik tai, ką narys pats deklaravo 2024 m. VRK kandidato anketoje.",
          "This is a history of mandates and parliamentary groups, not of party membership. The sources hold no dates of party membership, and neither a group nor a nominating list proves it. Only what the MP declared in the 2024 electoral commission form is shown.",
        )}
      </p>
      <h2>{say("Mandatų pokyčiai per kadenciją", "Mandate changes during the term")}</h2>
      {changes.length ? (
        <ul className="stays">
          {changes.map(({ day, m, text }) => (
            <li key={`${m.mp_id} ${text}`}>
              <small>{day}</small>
              <a href={`?mp=${m.mp_id}`}>{m.name}</a>: {text}
            </li>
          ))}
        </ul>
      ) : (
        <p>{say("Įraše pokyčių nėra.", "The record shows none.")}</p>
      )}
      <h2>{say("Seimo nariai", "MPs")}</h2>
      {value.members.map((m) => {
        const declared = election2024[m.mp_id];
        return (
          <article key={m.mp_id}>
            <a className="subject" href={`?mp=${m.mp_id}`}>
              {m.name}
            </a>
            <dl className="history">
              <dt>{say("Mandatas", "Mandate")}</dt>
              <dd>
                {m.date_from} – {m.date_to ?? ongoing(at)} ·{" "}
                {m.elected_via === "constituency"
                  ? say("vienmandatėje apygardoje", "elected in a constituency") +
                    (m.constituency ? ` (${m.constituency})` : "")
                  : m.elected_via === "list"
                    ? say("pagal sąrašą", "elected from the list")
                    : say("išrinkimo būdas nenurodytas", "how elected is not recorded")}
              </dd>
              <dt>{say("Frakcijos", "Parliamentary groups")}</dt>
              <dd>
                {withGaps(m).map((g) => (
                  <span key={`${g.from} ${g.name}`}>
                    {g.name ?? <i>{say("frakcija įraše nenurodyta", "no group recorded")}</i>}{" "}
                    <small>
                      {g.from} – {g.to ?? ongoing(at)}
                    </small>
                  </span>
                ))}
              </dd>
              <dt>{say("Deklaruota narystė partijoje, 2024 m.", "Party membership declared in 2024")}</dt>
              <dd>
                {!declared
                  ? say("anketos duomenų neturime", "we have no data from the form")
                  : (declared.party ??
                    say("tuometinės narystės įrašo neradome", "we found no entry of current membership"))}{" "}
                {declared && (
                  <a
                    href={`https://www.vrk.lt/statiniai/puslapiai/rinkimai/1544/rnk1870/kandidatai/KandidatasAnketa_rkndId-${declared.candidate}.html`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {say("VRK anketa", "Commission form")} ↗
                  </a>
                )}
              </dd>
            </dl>
            {m.source && (
              <a href={m.source} target="_blank" rel="noreferrer">
                {say("Seimo svetainė", "Seimas website")} ↗
              </a>
            )}
          </article>
        );
      })}
      <CoverageNote coverage={value.coverage} />
    </>
  );
}

export default function PartyRecord({ view, party }: { view: string; party: string }) {
  return (
    <div className="party-record">
      {view === "votes" ? (
        <Voting party={party} />
      ) : view === "differences" ? (
        <Differences party={party} />
      ) : view === "members" ? (
        <Members party={party} />
      ) : (
        <Mandates party={party} />
      )}
    </div>
  );
}
