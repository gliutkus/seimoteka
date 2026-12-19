import { ProfileLink } from "./Parties";
import { useState, useEffect } from "react";
import { getVote, type VoteView, type MemberChoice } from "./api/client";
import { election2024 } from "./election2024";
import { LanguageSwitch, useLang } from "./i18n";
import { CardBody, CHOICE_COLORS } from "./mp";
import { MpPortrait } from "./MpPortrait";

type Basis = "declared" | "nomination" | "membership";

function affiliation(m: MemberChoice, basis: string) {
  if (basis === "declared") return election2024[m.mp_id]?.party;
  if (basis === "nomination" && !m.nominated_by?.startsWith("Išsikėlė")) return m.nominated_by;
  if (basis === "membership") return m.party_at_vote;
}

export function PartyLink({ name, basis, vote }: { name: string; basis: Basis; vote: number }) {
  const params = new URLSearchParams({ party: name, basis, vote: String(vote) });
  return (
    <a
      className="font-semibold text-[#00765c] underline decoration-[#9abfb3] underline-offset-2 hover:decoration-current"
      href={`?${params}`}
    >
      {name} ↗
    </a>
  );
}

export default function PartyPage({ params }: { params: URLSearchParams }) {
  const { lang, t } = useLang();
  const lt = lang === "lt";
  const name = params.get("party");
  const id = Number(params.get("vote"));
  const basis = params.get("basis") ?? "";
  const [vote, setVote] = useState<VoteView>();
  const [failed, setFailed] = useState(false);
  const [choice, setChoice] = useState("");
  const [expanded, setExpanded] = useState<number>();
  useEffect(() => {
    if (!Number.isSafeInteger(id) || !id) {
      setFailed(true);
      return;
    }
    let live = true;
    getVote(id).then(
      (v) => {
        if (live) setVote(v);
      },
      () => {
        if (live) setFailed(true);
      },
    );
    return () => {
      live = false;
    };
  }, [id]);
  const members = vote?.members.filter((m) => name && affiliation(m, basis) === name) ?? [];
  const counts = new Map<string, number>();
  for (const m of members) counts.set(m.choice, (counts.get(m.choice) ?? 0) + 1);
  const groups = [...counts].sort((a, b) => b[1] - a[1]);
  const cast = members.length - (counts.get("nebalsavo") ?? 0);
  const top = groups.find(([key]) => key !== "nebalsavo")?.[1] ?? 0;
  const scope =
    basis === "declared"
      ? lt
        ? "Narystę šioje organizacijoje deklaravo 2024 m. VRK anketoje. Vėliau narystė galėjo keistis."
        : "Declared membership in this organisation in the 2024 election filing. Membership may have changed since."
      : basis === "nomination"
        ? lt
          ? "Ši partija iškėlė šiuos kandidatus. Tai nepatvirtina narystės partijoje."
          : "Nominated by this party. Nomination does not establish membership."
        : lt
          ? "Partijos nariai balsavimo metu."
          : "Party members at the time of this vote.";
  const visible = members.filter((m) => !choice || m.choice === choice);
  return (
    <div className="min-h-screen bg-[#f3f5ef] text-[#142e29]">
      <main className="mx-auto max-w-5xl px-4 pb-14 sm:px-8">
        <header className="flex items-center justify-between border-b border-[#cedbd5] py-5">
          <a href="/" className="text-xl font-bold tracking-tight">
            Seimoteka
          </a>
          <LanguageSwitch />
        </header>
        <a className="my-6 inline-block text-sm font-medium text-[#00765c]" href={id ? `?v=${id}` : "/"}>
          ← {lt ? "Grįžti į balsavimą" : "Back to vote"}
        </a>
        {failed ? (
          <p role="alert">{t.record.failed}</p>
        ) : !vote ? (
          <p>{t.record.loading}</p>
        ) : !members.length ? (
          <p role="alert">{lt ? "Šiame balsavime grupė nerasta." : "Group not found in this vote."}</p>
        ) : (
          <>
            <p className="text-xs font-semibold tracking-widest text-[#00765c] uppercase">
              {lt ? "Politinė organizacija" : "Political organisation"} · 2024–2028
            </p>
            <h1 className="mt-2 mb-6 max-w-3xl text-3xl font-semibold tracking-tight sm:text-5xl">{name}</h1>
            <ProfileLink name={name!} />
            <section className="grid gap-6 rounded-3xl bg-[#143e35] p-6 text-white sm:grid-cols-[1.4fr_1fr] sm:p-8">
              <div>
                <p className="text-sm text-[#beebd5]">
                  {t.record.vote} · {vote.voted_at}
                </p>
                <h2 className="my-3 text-xl leading-snug font-medium">{vote.subject ?? t.record.noSubject}</h2>
                <p className="text-sm text-[#d3e2dd]">{scope}</p>
              </div>
              <div className="self-center">
                <p className="text-4xl font-semibold tracking-tight">
                  {cast} / {members.length}
                </p>
                <p className="mt-1 text-sm text-[#d3e2dd]">
                  {lt ? "Balsavo iš įrašytų grupės narių" : "Voted out of those listed in this group"}
                </p>
                <div className="my-4 flex h-3 overflow-hidden rounded-full bg-white/10" aria-hidden="true">
                  {groups.map(([key, n]) => (
                    <span
                      key={key}
                      style={{ width: (100 * n) / members.length + "%", background: CHOICE_COLORS[key] ?? "#889999" }}
                    />
                  ))}
                </div>
                <p className="font-medium">
                  {cast < 2
                    ? lt
                      ? "Per mažai balsų vieningumui vertinti"
                      : "Too few votes to assess agreement"
                    : top === cast
                      ? lt
                        ? "Visi balsavusieji balsavo vienodai"
                        : "All voters agreed"
                      : lt
                        ? `Balsai išsiskyrė · didžiausia grupė ${top} iš ${cast}`
                        : `Split vote · largest bloc ${top} of ${cast}`}
                </p>
              </div>
            </section>
            <h2 className="mt-8 mb-3 text-xl font-semibold">
              {lt ? "Kaip balsavo Seimo nariai?" : "How did MPs vote?"}
            </h2>
            <div className="mb-4 flex flex-wrap gap-2">
              {([["", members.length], ...groups] as [string, number][]).map(([key, n]) => (
                <button
                  key={key}
                  aria-pressed={choice === key}
                  onClick={() => {
                    setChoice(key);
                    setExpanded(undefined);
                  }}
                  className="flex items-center gap-2 rounded-full border border-[#ccd9d1] bg-white px-4 py-2 text-sm aria-pressed:bg-[#00765c] aria-pressed:text-white"
                >
                  {key && (
                    <span
                      className="size-2.5 rounded-full ring-1 ring-white/60"
                      style={{ background: CHOICE_COLORS[key] }}
                    />
                  )}
                  {key ? (t.choices[key] ?? key) : lt ? "Visi" : "All"} · {n}
                </button>
              ))}
            </div>
            <div className="divide-y divide-[#e2eae6] rounded-2xl bg-white px-4">
              {visible.map((m) => (
                <div key={m.mp_id} className="py-3">
                  <div className="flex items-center gap-3">
                    <MpPortrait id={m.mp_id} name={m.name} url={m.portrait_url} />
                    <div className="min-w-0 flex-1">
                      <a className="font-semibold hover:underline" href={`?mp=${m.mp_id}`}>
                        {m.name}
                      </a>
                      <p className="text-sm text-[#45645c]">
                        {m.fraction ?? t.record.groupMissing} · {t.choices[m.choice] ?? m.choice}
                      </p>
                    </div>
                    <button
                      aria-expanded={expanded === m.mp_id}
                      onClick={() => setExpanded(expanded === m.mp_id ? undefined : m.mp_id)}
                      className="rounded-xl bg-[#eff5f1] px-3 py-2 text-sm font-medium text-[#00765c]"
                    >
                      {lt ? "Veikla" : "Activity"} {expanded === m.mp_id ? "−" : "+"}
                    </button>
                  </div>
                  {expanded === m.mp_id && (
                    <div className="mt-3 border-l-2 border-[#00765c] pl-4 text-sm">
                      <CardBody id={m.mp_id} />
                    </div>
                  )}
                </div>
              ))}
            </div>
          </>
        )}
      </main>
    </div>
  );
}
