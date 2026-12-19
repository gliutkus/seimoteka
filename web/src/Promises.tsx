import { useEffect, useState } from "react";
import { getPromises, type Promises as Tracker } from "./api/client";
import { useLang } from "./i18n";
import "./promises.css";

type Bill = Tracker["passages"][number]["bills"][number];
type Vote = Bill["votes"][number];
type Passage = { i: number; heading: string | null; text: string; topics: string[] };

const FIRST_BILLS = 3;
const squash = (s: string) => s.replace(/\s+/g, " ").trim();

/** A programme's passages, each with the bills a search found on the same subject
 *  and every vote on them. It shows what is on record and what is missing; it never
 *  says whether a promise was kept. */
export default function Promises({ id, page, passages }: { id: number; page: number; passages: Passage[] }) {
  const { lang } = useLang(),
    lt = lang === "lt";
  const [found, setFound] = useState<{ id: number; data?: Tracker }>();
  useEffect(() => {
    let current = true;
    getPromises(id)
      .then((data) => current && setFound({ id, data }))
      .catch(() => current && setFound({ id }));
    return () => {
      current = false;
    };
  }, [id]);
  const loading = found?.id !== id;
  const data = loading ? undefined : found?.data;
  const bills = new Map(data?.passages.map((p) => [squash(p.text), p.bills]));
  const pdf = "/parties/vrk-2024.pdf#page=" + page;
  const withBills = data?.passages.filter((p) => p.bills.length).length ?? 0;
  return (
    <div className="promises">
      <p className="fine">
        {lt
          ? "Programos ištraukos pateiktos originalo tvarka. Prie jų rodomi Seimo projektai, kuriuos pagal tekstą rado paieška, ir visi balsavimai dėl jų. Paieška nežino, ar projektas pažadui padeda, ar prieštarauja: spręskite perskaitę projektą. Balsas „už“ dar neįrodo, kad pažadas įvykdytas, todėl vertinimų čia nėra."
          : "Programme excerpts in original order, with the bills a text search found on the same subject and every vote on them. The search cannot tell whether a bill helps the promise or works against it: read the bill to judge. A vote for a bill does not establish that a promise was fulfilled, so there are no ratings here."}{" "}
        <a href={pdf} target="_blank" rel="noreferrer">
          VRK · {page} {lt ? "psl." : "p."} ↗
        </a>
      </p>
      {data && (
        <p className="fine">
          {lt
            ? `Projektų rasta ${withBills} iš ${data.passages.length} ištraukų: rodome tik artimas atitiktis, todėl jų nedaug. Projektų tekstai iki ${data.bill_texts_until ?? "?"}, balsavimai iki ${data.votes_until ?? "?"}.`
            : `Bills were found for ${withBills} of ${data.passages.length} excerpts: only close matches are shown, so there are few. Bill texts to ${data.bill_texts_until ?? "?"}, votes to ${data.votes_until ?? "?"}.`}
        </p>
      )}
      {!loading && !data && (
        <p role="alert">
          {lt
            ? "Su pažadais susietų projektų įkelti nepavyko. Tai nereiškia, kad jų nėra."
            : "The bills paired with these promises could not be loaded. That does not mean there are none."}
        </p>
      )}
      {passages.map((p) => {
        const own = bills.get(squash(p.text));
        const votes = own?.reduce((n, b) => n + b.votes.length, 0) ?? 0;
        return (
          <details key={p.i}>
            <summary>
              <span className="kicker">
                {String(p.i + 1).padStart(2, "0")} · {p.topics.join(" / ") || (lt ? "Programa" : "Programme")}
              </span>
              <span className="excerpt" lang="lt">
                {p.heading && <b>{p.heading} </b>}
                {p.text}
              </span>
              <span className={own?.length ? "status" : "status none"}>
                {loading
                  ? lt
                    ? "Įkeliama…"
                    : "Loading…"
                  : !own
                    ? lt
                      ? "Projektai neįkelti"
                      : "Bills not loaded"
                    : own.length
                      ? lt
                        ? `Projektai: ${own.length} · balsavimai: ${votes}`
                        : `Bills: ${own.length} · votes: ${votes}`
                      : lt
                        ? "Projektų nerasta"
                        : "No bills found"}{" "}
                ↓
              </span>
            </summary>
            <a href={pdf} target="_blank" rel="noreferrer">
              {lt ? "Atverti programos puslapį" : "Open programme page"} ↗
            </a>
            {own?.length === 0 && (
              <p className="fine">
                {lt
                  ? `Paieška šiai ištraukai projektų nerado. Tai nereiškia, kad nieko nedaryta: paieška gali praleisti kitais žodžiais parašytą projektą, o projektų tekstai įkelti tik iki ${data?.bill_texts_until ?? "?"}. Vyriausybės ir savivaldybių darbų čia nėra.`
                  : `The search found no bills for this excerpt. That does not mean nothing was done: it can miss a bill worded differently, and bill texts are loaded only to ${data?.bill_texts_until ?? "?"}. Government and municipal actions are not covered.`}
              </p>
            )}
            {own && data && <Bills bills={own} data={data} passage={p.text} />}
          </details>
        );
      })}
    </div>
  );
}

function Bills({ bills, data, passage }: { bills: Bill[]; data: Tracker; passage: string }) {
  const { lang } = useLang(),
    lt = lang === "lt";
  const [all, setAll] = useState(false);
  const shown = all ? bills : bills.slice(0, FIRST_BILLS);
  return (
    <>
      {shown.map((b) => (
        <BillCard key={b.bill} bill={b} data={data} passage={passage} />
      ))}
      {shown.length < bills.length && (
        <button className="expand" onClick={() => setAll(true)}>
          {lt ? "Daugiau projektų" : "More bills"} · {bills.length - shown.length}
        </button>
      )}
    </>
  );
}

function BillCard({ bill, data, passage }: { bill: Bill; data: Tracker; passage: string }) {
  const { lang } = useLang(),
    lt = lang === "lt";
  const [all, setAll] = useState(false);
  const main = bill.votes.filter((v) => v.motion !== "other");
  const other = bill.votes.filter((v) => v.motion === "other");
  const note = lt ? bill.note_lt : bill.note_en;
  return (
    <section>
      <span className={bill.reviewed ? "match reviewed" : "match"}>
        {bill.reviewed
          ? `${lt ? "Ryšys patikrintas" : "Link checked"} ${bill.reviewed_on}`
          : lt
            ? "Rado paieška, žmogus netikrino"
            : "Found by search, not checked by a person"}
      </span>
      <h3 lang="lt">{bill.title}</h3>
      <a href={bill.source} target="_blank" rel="noreferrer">
        {lt ? "Projektas" : "Bill"} {bill.bill_number} ↗
      </a>
      {squash(bill.sentence) !== squash(passage) && (
        <p className="pair">
          <b>{lt ? "Pažadas" : "Promise"}</b> <span lang="lt">{bill.sentence}</span>
        </p>
      )}
      <p className="pair">
        <b>{lt ? "Projekto tekstas" : "Bill text"}</b>{" "}
        <span lang="lt">
          {bill.section && !bill.excerpt.startsWith(bill.section) && <>{bill.section} </>}
          {bill.excerpt}
        </span>
      </p>
      {note && <p className="pair">{note}</p>}
      {bill.stages.length > 0 && (
        <>
          <h4>{lt ? "Svarstymas Seime" : "Stages in parliament"}</h4>
          <ul>
            {bill.stages.map((s, i) => (
              <li key={i}>
                <a href={s.source} target="_blank" rel="noreferrer">
                  {s.day}
                </a>{" "}
                <span lang="lt">{s.stage}</span> · {s.bill_number}
              </li>
            ))}
          </ul>
        </>
      )}
      <h4>{lt ? "Balsavimai" : "Votes"}</h4>
      {bill.votes.length === 0 ? (
        <p className="fine">
          {lt
            ? `Balsavimų su vardiniais rezultatais dėl šio projekto iki ${data.votes_until ?? "?"} neturime.`
            : `We hold no votes with individual results on this bill up to ${data.votes_until ?? "?"}.`}
        </p>
      ) : (
        <p className="fine">
          {data.nominees
            ? lt
              ? "Skaičiuojami 2024 m. šio sąrašo iškelti Seimo nariai, kad ir kurioje frakcijoje jie būtų. „Nebalsavo“ nepasako, ar narys buvo salėje."
              : "Counts cover the MPs this list nominated in 2024, whatever their group. “Did not vote” does not say whether the MP was in the chamber."
            : lt
              ? "Šio sąrašo iškeltų Seimo narių nėra, todėl rodomas tik viso Seimo rezultatas."
              : "This list has no nominated MPs in parliament, so only the result of the whole chamber is shown."}
        </p>
      )}
      {main.map((v) => (
        <VoteRow key={v.vote_id} vote={v} data={data} />
      ))}
      {all && other.map((v) => <VoteRow key={v.vote_id} vote={v} data={data} />)}
      {other.length > 0 && !all && (
        <button className="expand" onClick={() => setAll(true)}>
          {lt ? "Balsavimai dėl pataisų ir procedūros" : "Votes on amendments and procedure"} · {other.length}
        </button>
      )}
    </section>
  );
}

function VoteRow({ vote: v, data }: { vote: Vote; data: Tracker }) {
  const { lang, t } = useLang(),
    lt = lang === "lt";
  const choices = v.formulation_a
    ? (["a", "b", "susilaike", "nebalsavo"] as const)
    : (["uz", "pries", "susilaike", "nebalsavo"] as const);
  const listed = choices.some((c) => v[c] > 0);
  return (
    <article>
      <small>
        {[v.voted_at, v.bill_number, v.stage].filter(Boolean).join(" · ")} · <b>{v.result ?? "—"}</b>
      </small>
      <a className="subject" href={`?v=${v.vote_id}`} lang="lt">
        {v.formulation ??
          (v.formulation_a ? (lt ? "Alternatyvus balsavimas" : "Alternative vote") : t.record.noSubject)}
      </a>
      {v.formulation_a && (
        <p lang="lt">
          A: {v.formulation_a}
          <br />
          B: {v.formulation_b}
        </p>
      )}
      {v.motion === "reject" && (
        <p>
          {lt
            ? "Balsuota, ar projektą atmesti arba grąžinti, todėl balsas už tokį siūlymą nėra balsas už projektą."
            : "This vote was on rejecting or returning the bill, so a vote for that motion is not a vote for the bill."}
        </p>
      )}
      {data.nominees > 0 &&
        (listed ? (
          <a
            className="counts"
            href={"?" + new URLSearchParams({ party: data.party, basis: "nomination", vote: String(v.vote_id) })}
            aria-label={choices.map((c) => `${t.choices[c]} ${v[c]}`).join(", ")}
          >
            {choices.map((c) => (
              <span key={c} className={v[c] ? c : `${c} zero`}>
                <b>{v[c]}</b>
                {t.choices[c]}
              </span>
            ))}
          </a>
        ) : (
          <p>{lt ? "Šio sąrašo iškeltų narių balsavime nebuvo." : "No MP nominated by this list was on this roll."}</p>
        ))}
      <small>
        {!v.formulation_a &&
          `${lt ? "Visas Seimas" : "Whole chamber"}: ${t.choices.uz} ${v.total_for}, ${t.choices.pries} ${v.total_against}, ${t.choices.susilaike} ${v.total_abstain} · `}
        <a href={v.source} target="_blank" rel="noreferrer">
          lrs.lt ↗
        </a>
      </small>
    </article>
  );
}
