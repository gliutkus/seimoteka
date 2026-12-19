import { useEffect, useState } from "react";
import type { components } from "./api/schema";
import { useLang } from "./i18n";
import "./projects.css";

type Schemas = components["schemas"];
type Page = Schemas["Projects"];
type Project = Schemas["Project"];
type Signer = Schemas["Signer"];
type Capacity = Signer["capacity"];

const PAGE = 20;
const CAPACITIES: [Capacity, string, string][] = [
  ["member", "Asmeniškai, kaip Seimo nariai", "Individually, as MPs"],
  ["office", "Kaip Seimo Pirmininkas ar pavaduotojas", "As Speaker or deputy Speaker"],
  ["body", "Komiteto ar kitos institucijos vardu", "For a committee or another body"],
];
const KINDS: [Project["kind"], string, string][] = [
  ["law", "Įstatymas", "Law"],
  ["amendment", "Pakeitimas ar panaikinimas", "Amendment or repeal"],
  ["resolution", "Seimo nutarimas", "Seimas resolution"],
  ["political_resolution", "Rezoliucija", "Political resolution"],
];
const OUTCOMES: [string, string, string][] = [
  ["adopted", "Priimtas", "Adopted"],
  ["not_adopted", "Nepriimtas balsuojant", "Voted down at adoption"],
  ["no_decision", "Balsuota, sprendimas nepriimtas", "Voted, no decision reached"],
  ["rejected", "Atmestas", "Rejected"],
  ["returned", "Grąžintas iniciatoriams tobulinti", "Returned to its initiators"],
  ["not_approved", "Nepritarta", "Not approved"],
  ["veto_upheld", "Po Prezidento veto laikomas nepriimtu", "Not adopted after the President’s veto"],
  ["not_recorded", "Baigtis neužfiksuota", "Outcome not recorded"],
];
const STAGES: Record<string, string> = {
  Pateikimas: "Presentation",
  Svarstymas: "Consideration",
  Priėmimas: "Adoption",
  "Grąžinto įstatymo pateikimas": "Presentation of the returned law",
};

/** A list's projects, or with `mp` only those that MP signed. */
export default function Projects({ party, q, mp }: { party: string; q: string; mp?: number }) {
  const { lang } = useLang(),
    lt = lang === "lt";
  const [capacity, setCapacity] = useState<Capacity>("member");
  const [kind, setKind] = useState("");
  const [outcome, setOutcome] = useState("");
  const [limit, setLimit] = useState(PAGE);
  // Kept with what it answers: a list is never shown under filters it was not asked for.
  const asked = JSON.stringify([party, q, mp, capacity, kind, outcome]);
  const [page, setPage] = useState<Page & { asked: string }>();
  const [failed, setFailed] = useState(false);

  useEffect(() => setLimit(PAGE), [party, q, mp, capacity, kind, outcome]);
  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams({
      party,
      capacity,
      q,
      limit: String(Math.min(limit, 100)),
    });
    if (mp) query.set("mp", String(mp));
    if (kind) query.set("kind", kind);
    if (outcome) query.set("outcome", outcome);
    // Typing in the search box asks once it pauses.
    const timer = setTimeout(async () => {
      try {
        const get = async (offset: number): Promise<Page> => {
          query.set("offset", String(offset));
          const response = await fetch("/api/projects?" + query, {
            signal: controller.signal,
          });
          if (!response.ok) throw Error();
          return response.json();
        };
        const first = await get(0);
        // The API gives at most 100 at once.
        for (let n = 100; n < Math.min(limit, first.total); n += 100) first.items.push(...(await get(n)).items);
        setPage({ ...first, asked });
        setFailed(false);
      } catch {
        if (!controller.signal.aborted) setFailed(true);
      }
    }, 200);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [party, q, capacity, kind, outcome, limit]);

  const n = (value: number) => value.toLocaleString(lt ? "lt-LT" : "en-GB");
  const options = (rows: [string, string, string][]) =>
    rows.map(([key, a, b]) => (
      <option key={key} value={key}>
        {lt ? a : b}
      </option>
    ));
  const c = page?.coverage;
  const empty = c && !c.named && !c.not_stated && !c.members_unnamed;
  return (
    <div className="projects">
      <p className="fine">
        {mp
          ? lt
            ? "Projektai, kuriuos pasirašė šis Seimo narys."
            : "Projects signed by this MP."
          : lt
            ? "Projektai, kuriuos pasirašė 2024 m. šio sąrašo iškelti Seimo nariai. Tai nėra partijos narystė ir nereiškia, kad projektą teikė partija."
            : "Projects signed by MPs nominated on this list in 2024. This is not party membership, and it does not mean the party submitted the project."}{" "}
        {lt
          ? "Projektas skaičiuojamas vieną kartą, kad ir kiek turėtų redakcijų."
          : "Each project counts once, however many revisions it has."}
      </p>
      <div className="filters">
        <select
          aria-label={lt ? "Kaip pateikta" : "Submitted as"}
          value={capacity}
          onChange={(e) => setCapacity(e.target.value as Capacity)}
        >
          {options(CAPACITIES)}
        </select>
        <select aria-label={lt ? "Rūšis" : "Type"} value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">{lt ? "Visos rūšys" : "All types"}</option>
          {options(KINDS)}
        </select>
        <select aria-label={lt ? "Baigtis" : "Outcome"} value={outcome} onChange={(e) => setOutcome(e.target.value)}>
          <option value="">{lt ? "Visos baigtys" : "All outcomes"}</option>
          {OUTCOMES.filter(([key]) => key === outcome || page?.outcomes[key]).map(([key, a, b]) => (
            <option key={key} value={key}>
              {(lt ? a : b) + (page?.outcomes[key] ? ` (${page.outcomes[key]})` : "")}
            </option>
          ))}
        </select>
      </div>
      {c && !empty && (
        <p className="fine coverage">
          {lt
            ? `Duomenys neišsamūs. Iš ${n(c.with_text)} projektų, kurių tekstus turime, teikėjas įvardytas ${n(c.named)}. Dar ${n(c.members_unnamed)} nurodyta, kad teikia Seimo nariai, bet vardų nėra, o ${n(c.not_stated)} teikėjas nenurodytas. Projekto nebuvimas šiame sąraše nereiškia, kad jo nebuvo.`
            : `Coverage is incomplete. Of ${n(c.with_text)} projects whose text we hold, ${n(c.named)} name who submitted them. Another ${n(c.members_unnamed)} say that MPs did but print no names, and ${n(c.not_stated)} name nobody. A project missing here may still exist.`}{" "}
          {lt
            ? `Projektų tekstai iki ${c.last_text}, darbotvarkės iki ${c.last_agenda}, balsavimai iki ${c.last_vote}.`
            : `Project texts through ${c.last_text}, agendas through ${c.last_agenda}, votes through ${c.last_vote}.`}
        </p>
      )}
      {failed ? (
        <p role="alert">{lt ? "Projektų įkelti nepavyko." : "The projects could not be loaded."}</p>
      ) : page?.asked !== asked ? (
        <p>{lt ? "Kraunama…" : "Loading…"}</p>
      ) : empty ? (
        <p>{lt ? "Projektų teikėjų duomenys dar neįkelti." : "Data on who submitted projects is not loaded yet."}</p>
      ) : (
        <>
          <p role="status" className="total">
            {lt ? "Rasta projektų" : "Projects found"}: <b>{n(page.total)}</b>
          </p>
          {page.items.map((item) => (
            <Item key={item.project} item={item} party={party} capacity={capacity} />
          ))}
          {page.items.length < page.total && (
            <button className="expand" onClick={() => setLimit(limit + PAGE)}>
              {lt ? "Daugiau projektų" : "More projects"} · {n(page.total - page.items.length)}
            </button>
          )}
        </>
      )}
    </div>
  );
}

function Item({ item, party, capacity }: { item: Project; party: string; capacity: Capacity }) {
  const { lang } = useLang(),
    lt = lang === "lt";
  const label = (rows: [string, string, string][], key: string) => rows.find(([k]) => k === key)?.[lt ? 1 : 2];
  // The first text of the project that puts it in this list.
  const signed = item.texts.find((text) =>
    text.signers.some((s) => s.capacity === capacity && s.nominated_by === party && !s.withdrawn),
  );
  const signers = signed?.signers.filter((s) => s.capacity === capacity && !s.withdrawn) ?? [];
  const here = signers.filter((s) => s.nominated_by === party).length;
  const latest = item.texts[item.texts.length - 1];
  const decision = item.decision;
  const stage = item.progress && (lt ? item.progress.stage : (STAGES[item.progress.stage] ?? item.progress.stage));
  return (
    <article>
      <small>
        {item.project} · {label(KINDS, item.kind)}
        {item.earlier_term && <> · {lt ? "registruotas ankstesnę kadenciją" : "registered in an earlier term"}</>}
      </small>
      <a className="subject" lang="lt" href={latest.url} target="_blank" rel="noreferrer">
        {item.title} ↗
      </a>
      <dl>
        <dt>
          {signers.length > 1
            ? `${lt ? "Pasirašė" : "Signers"} (${signers.length})`
            : capacity === "member"
              ? lt
                ? "Pateikė"
                : "Author"
              : lt
                ? "Teikėjas"
                : "Submitted by"}
        </dt>
        <dd>
          <Names signers={signers.slice(0, 4)} roles={capacity !== "member"} />
          {signers.length > 4 && (lt ? ` ir dar ${signers.length - 4}` : ` and ${signers.length - 4} more`)}
          {signers.length > 1 && <small>{lt ? `Iš šio sąrašo: ${here}` : `Nominated on this list: ${here}`}</small>}
          {signed && signed.number !== item.project && (
            <small>
              {lt
                ? `Pagal redakciją ${signed.number}, ne pirminį tekstą`
                : `From revision ${signed.number}, not the original text`}
            </small>
          )}
        </dd>
        <dt>{lt ? "Pirmą kartą darbotvarkėje" : "First on the agenda"}</dt>
        <dd>{item.first_considered ?? (lt ? "neužfiksuota" : "not recorded")}</dd>
        <dt>{lt ? "Paskutinis užfiksuotas etapas" : "Last recorded stage"}</dt>
        <dd>{stage ? `${stage}, ${item.progress!.day}` : lt ? "neužfiksuotas" : "not recorded"}</dd>
        <dt>{lt ? "Baigtis" : "Outcome"}</dt>
        <dd>
          {decision ? (
            <>
              {label(OUTCOMES, decision.outcome)}, {decision.day}{" "}
              {decision.has_page && <a href={`?v=${decision.vote_id}`}>{lt ? "Balsavimas" : "Vote"} →</a>}
            </>
          ) : lt ? (
            "neužfiksuota"
          ) : (
            "not recorded"
          )}
        </dd>
      </dl>
      <details>
        <summary>
          {lt ? "Tekstai ir visi teikėjai" : "Texts and all signers"} ({item.texts.length}) ↓
        </summary>
        <ul>
          {item.texts.map((text) => (
            <li key={text.url}>
              <a href={text.url} target="_blank" rel="noreferrer">
                {text.number} ↗
              </a>{" "}
              {text.signers.length ? (
                <Names signers={text.signers} roles />
              ) : text.statement === null ? (
                lt ? (
                  "tekstas neperskaitytas"
                ) : (
                  "text not read"
                )
              ) : text.unnamed_role ? (
                <>
                  <span lang="lt">{text.unnamed_role}</span>: {lt ? "vardai nenurodyti" : "no names printed"}
                </>
              ) : lt ? (
                "teikėjas tekste nenurodytas"
              ) : (
                "the text names no submitter"
              )}
            </li>
          ))}
        </ul>
      </details>
    </article>
  );
}

/** Signers in the order printed, each role once. A name that is no MP's is plain text. */
function Names({ signers, roles }: { signers: Signer[]; roles?: boolean }) {
  const { lang } = useLang(),
    lt = lang === "lt";
  return signers.map((s, i) => (
    <span key={i}>
      {i > 0 && ", "}
      {roles && s.role && s.role !== signers[i - 1]?.role && (
        <span lang="lt">
          {s.role}
          {s.name && ": "}
        </span>
      )}
      {s.mp_id ? <a href={`?mp=${s.mp_id}`}>{s.name}</a> : s.name}
      {s.name && !s.mp_id && roles && (lt ? " (nesusieta su Seimo nariu)" : " (not matched to an MP)")}
      {s.withdrawn && (lt ? " (atsiėmė parašą)" : " (withdrew the signature)")}
    </span>
  ));
}
