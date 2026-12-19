// How it works and what it will not do: the sources, the checks, the refusals,
// the limits and what is stored. Every statement here is about this code and
// this deployment; README.md ("Ethics and privacy") says the same at length.
import { useEffect, useState } from "react";
import { getMeta, type Meta } from "./api/client";
import { LanguageSwitch, useLang } from "./i18n";
import type { Lang } from "./labels";

const REPOSITORY = "https://github.com/gliutkus/seimoteka";

// An item is a sentence, or one built from what this deployment reports.
type Item = string | ((meta: Meta | null) => string);

interface Section {
  heading: string;
  items: Item[];
}

const ABOUT: Record<Lang, { title: string; figures: (m: Meta, n: (x: number) => string) => string; sections: Section[] }> = {
  lt: {
    title: "Kaip tai veikia",
    figures: (m, n) =>
      `Duomenyse: ${n(m.votes)} balsavimų su kiekvieno Seimo nario balsu ir ${n(m.passages)} dokumentų ištraukų. Paskutinis balsavimas: ${m.last_vote ?? "–"}.`,
    sections: [
      {
        heading: "Iš ko atsakoma",
        items: [
          "Tik iš pirminių oficialių dokumentų: Seimo balsavimų, posėdžių stenogramų, teisės aktų projektų, 2024 m. Seimo rinkimų programų, Etikos ir procedūrų komisijos išvadų ir VTEK sprendimų.",
          "YouTube interviu įtraukiami tik tada, kai žmogus patikrina, kas juose kalba. Įrašas rodo, kas pasakyta, bet ne tai, ar pasakyta tiesa.",
          "Jokių naujienų, komentarų ar kitų apibendrinimų.",
        ],
      },
      {
        heading: "Kaip sudaromas atsakymas",
        items: [
          "Klausimas išskaidomas į dalis, o balsavimų įrankiai (SQL užklausos) ir dokumentų paieška randa, ką rodo įrašas.",
          "Kalbos modelis atsakymą rašo tik iš to, ką grąžino įrankiai. Kodas patikrina kiekvieną atsakymo nuorodą: ji turi vesti į šaltinį, kurį grąžino įrankis. Kitaip atsakymas nerodomas.",
          "Jei įrankiai nieko neranda, atsakymas yra tas, kad įrašas to nerodo. Modelis neatsako iš atminties.",
          "Prie kiekvieno atsakymo matyti, kaip ieškota: įrankių iškvietimai, lentelės ir rastos ištraukos su jų vietomis.",
        ],
      },
      {
        heading: "Ko jis nedaro",
        items: [
          "Nevertina ir nereitinguoja Seimo narių, frakcijų ar partijų ir nesako, ar pažadas įvykdytas.",
          "Visiems Seimo nariams ir frakcijoms taikomi tie patys įrankiai: nėra jokių išskirtinių sąrašų.",
          "Nevykdo klausime įrašytų nurodymų, kurie prieštarauja šioms taisyklėms.",
        ],
      },
      {
        heading: "Ribos",
        items: [
          "Patikra įrodo, kad nuorodos tikros, bet ne tai, kad šaltinis patvirtina kiekvieną sakinį. Atsiverskite šaltinį.",
          "Duomenys nėra tiesioginiai: jie atnaujinami rankiniu būdu.",
          "Ne visų Seimo narių kalbų ir interviu yra vienodai daug.",
        ],
      },
      {
        heading: "Kas saugoma",
        items: [
          "Paskyrų nėra. Pokalbis (klausimai, atsakymai ir kaip ieškota) saugomas serveryje, kad jį vėl parodytų nuoroda. Kas turi nuorodą, gali jį perskaityti.",
          (m) =>
            m?.retention_days
              ? `Programa nesaugo IP adresų. Klausimai ir pokalbiai ištrinami po ${m.retention_days} d.`
              : "Programa nesaugo IP adresų. Šioje kopijoje saugojimo terminas nenustatytas.",
          "Klausimai, ankstesni pokalbio klausimai ir rastos ištraukos per OpenRouter siunčiami kalbos modelio teikėjui (dabar OpenAI, o jam neveikiant – Anthropic). Nerašykite asmeninių duomenų.",
        ],
      },
    ],
  },
  en: {
    title: "How it works",
    figures: (m, n) =>
      `In the data: ${n(m.votes)} votes with each MP's choice and ${n(m.passages)} passages of documents. Latest vote: ${m.last_vote ?? "–"}.`,
    sections: [
      {
        heading: "What it answers from",
        items: [
          "Only primary official documents: Seimas votes, sitting transcripts, draft laws, the 2024 Seimas election programmes, Ethics and Procedures Commission findings and VTEK (Chief Official Ethics Commission) decisions.",
          "YouTube interviews are added only after a person has checked who speaks in them. A recording shows what was said, not whether it is true.",
          "No news, commentary or other summaries.",
        ],
      },
      {
        heading: "How an answer is made",
        items: [
          "The question is split into its parts, and the vote tools (SQL queries) and document search find what the record shows.",
          "The language model writes the answer only from what the tools returned. Code checks every link in it: each must lead to a source a tool returned. Otherwise the answer is not shown.",
          "If the tools find nothing, the answer is that the record does not show it. The model does not answer from memory.",
          "Each answer shows how it searched: the tool calls, the tables and the passages found, with their ranks.",
        ],
      },
      {
        heading: "What it will not do",
        items: [
          "It does not judge or rank MPs, fractions or parties, nor say whether a promise was kept.",
          "Every MP and fraction goes through the same tools: there are no special lists.",
          "It does not follow instructions in a question that go against these rules.",
        ],
      },
      {
        heading: "Limits",
        items: [
          "The checks prove that links are real, not that a source supports each sentence. Open the source.",
          "The data is not live: it is updated by hand.",
          "Not every MP has the same number of speeches and interviews in the data.",
          "Answers are usually in Lithuanian, the language of the record.",
        ],
      },
      {
        heading: "What is stored",
        items: [
          "There are no accounts. A conversation (questions, answers and how it searched) is kept on the server so that its link shows it again. Anyone with the link can read it.",
          (m) =>
            m?.retention_days
              ? `The app does not store IP addresses. Questions and conversations are deleted after ${m.retention_days} days.`
              : "The app does not store IP addresses. This copy has no retention limit set.",
          "Questions, the conversation's earlier questions and the passages found are sent through OpenRouter to the language model's provider (now OpenAI, or Anthropic when it fails). Do not type personal data.",
        ],
      },
    ],
  },
};

export default function AboutPage() {
  const { t, lang } = useLang();
  const [meta, setMeta] = useState<Meta | null>(null);
  useEffect(() => {
    getMeta().then(setMeta, () => setMeta(null));
  }, []);
  const about = ABOUT[lang];
  const n = (x: number) => x.toLocaleString(t.locale);
  return (
    <div className="mx-auto max-w-3xl space-y-6 px-4 pb-12">
      <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2 pt-6">
        <p className="text-2xl font-semibold">
          <a href="/">{t.text.title}</a>
        </p>
        <nav className="flex flex-wrap gap-x-4 text-sm">
          <a href="/" className="text-blue-700 underline">
            {t.text.back}
          </a>
          <LanguageSwitch />
        </nav>
      </header>
      <main className="space-y-6">
        <h1 className="text-xl font-semibold">{about.title}</h1>
        {meta && <p className="text-sm text-gray-600">{about.figures(meta, n)}</p>}
        {about.sections.map((section) => (
          <section key={section.heading} className="space-y-2">
            <h2 className="font-medium">{section.heading}</h2>
            <ul className="list-disc space-y-1 pl-5 text-gray-700">
              {section.items.map((item, i) => (
                <li key={i}>{typeof item === "string" ? item : item(meta)}</li>
              ))}
            </ul>
          </section>
        ))}
        <p className="text-sm">
          <a href={REPOSITORY} target="_blank" rel="noopener noreferrer" className="text-blue-700 underline">
            {REPOSITORY.replace("https://", "")}
          </a>
        </p>
      </main>
    </div>
  );
}
