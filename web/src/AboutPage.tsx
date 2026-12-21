// How it works and what it will not do: the sources, the checks, the refusals,
// the limits and what is stored. Every statement here is about this code and
// this deployment; README.md ("Privacy") says the same at length.
import { useEffect, useState } from "react";
import { getMeta, type Meta } from "./api/client";
import "./about.css";
import SiteHeader from "./SiteHeader";
import { useLang } from "./i18n";
import type { Lang } from "./labels";
import { WELCOME_VIDEO } from "./welcome";
import { WelcomePlayer } from "./WelcomeVideo";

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
      `Duomenyse: ${n(m.votes)} balsavimų su kiekvieno Seimo nario balsu ir ${n(m.passages)} dokumentų ištraukų. Paskutinis balsavimas: `,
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
          "Pokalbis (klausimai, atsakymai ir kaip ieškota) saugomas serveryje, kad jį vėl parodytų nuoroda. Kas turi nuorodą, gali jį perskaityti.",
          "Be paskyros galima užduoti kelis klausimus: jie skaičiuojami pagal atsitiktinį slapuką. Paskyroje saugomas el. paštas arba prisijungimo paslaugos (Google, Microsoft, Facebook) suteiktas ID, o prisijungimą palaiko kitas slapukas. Klausimai su paskyra nesiejami. Paskyrą galite ištrinti bet kada.",
          (m) =>
            m?.retention_days
              ? `Programa nesaugo IP adresų. Klausimai ir pokalbiai ištrinami po ${m.retention_days} d.`
              : "Programa nesaugo IP adresų. Šioje kopijoje saugojimo terminas nenustatytas.",
          "Skaičiuojame, kokie puslapiai atveriami, iš kur į juos ateinama ir kiek laiko jie matomi. Taip pat skaičiuojame dienos sumas: kiek kartų paspausti mygtukai, įvyko klaidų, kiek truko įkelti puslapius ir kiek klausimų sustabdė ribos. Šios sumos saugomos neribotai. Tam nenaudojami slapukai, o įrašai nesiejami nei tarpusavyje, nei su žmogumi. Jei įvertinate atsakymą, įvertinimas saugomas prie atsakymo ir su jumis nesiejamas. Projekto autorius gali skaityti užduotus klausimus, bet nemato, kas juos uždavė.",
          "Klausimai, ankstesni pokalbio klausimai ir rastos ištraukos per OpenRouter siunčiami kalbos modelio teikėjui (dabar OpenAI, o jam neveikiant – Anthropic). Nerašykite asmeninių duomenų.",
        ],
      },
    ],
  },
  en: {
    title: "How it works",
    figures: (m, n) =>
      `In the data: ${n(m.votes)} votes with each MP's choice and ${n(m.passages)} passages of documents. Latest vote: `,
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
          "A conversation (questions, answers and how it searched) is kept on the server so that its link shows it again. Anyone with the link can read it.",
          "A few questions can be asked without an account; they are counted with a random cookie. An account holds your email or the ID from the service you sign in with (Google, Microsoft, Facebook), and another cookie keeps you signed in. Questions are not linked to the account. You can delete it at any time.",
          (m) =>
            m?.retention_days
              ? `The app does not store IP addresses. Questions and conversations are deleted after ${m.retention_days} days.`
              : "The app does not store IP addresses. This copy has no retention limit set.",
          "We count which pages are opened, where people come to them from and how long they are visible. We also count, as totals for each day, buttons used, errors, loading times and questions a limit turned away; these totals are kept without a time limit. This uses no cookies, and the records are not tied to each other or to a person. If you rate an answer, the rating is kept with the answer, not with you. The project's author can read the questions asked, but does not see who asked them.",
          "Questions, the conversation's earlier questions and the passages found are sent through OpenRouter to the language model's provider (now OpenAI, or Anthropic when it fails). Do not type personal data.",
        ],
      },
    ],
  },
};

function Chamber() {
  return (
    <svg className="about-chamber" viewBox="-169 -169 338 180" aria-hidden="true">
      {[13, 17, 21, 25, 30, 35].map((count, row) => (
        <g key={row} fill={["#123c34", "#006d55", "#15896d", "#66ab89", "#a4cbb0", "#d0a33d"][row]}>
          {Array.from({ length: count }, (_, seat) => (
            <circle key={seat} r="5.6" cx={60 + row * 20} cy="0"
              transform={`rotate(${-180 * seat / (count - 1)})`} />
          ))}
        </g>
      ))}
    </svg>
  );
}

export default function AboutPage() {
  const { t, lang } = useLang();
  const [meta, setMeta] = useState<Meta | null>(null);
  useEffect(() => {
    getMeta().then(setMeta, () => setMeta(null));
  }, []);
  const about = ABOUT[lang];
  const n = (x: number) => x.toLocaleString(t.locale);
  const lt = lang === "lt";
  const ids = ["sources", "answers", "principles", "limits", "privacy"];
  return (
    <div className="about-page">
      <SiteHeader><a href="/">{t.text.back}</a></SiteHeader>
      <main>
        <div className="about-intro">
          <div>
            <h1>{about.title}</h1>
            <p>{lt
              ? "Seimoteka padeda sužinoti, kaip balsavo Seimo nariai ir ką jie sakė. Prie atsakymo rasite nuorodas į šaltinius."
              : "Seimoteka helps you find out how MPs voted and what they said. Each answer includes links to the sources."}</p>
          </div>
          <Chamber />
        </div>
        {meta && <p className="about-data">{about.figures(meta, n)}<time className="whitespace-nowrap">{meta.last_vote ?? "–"}</time>.</p>}
        {WELCOME_VIDEO && (
          <div className="mx-auto my-10 max-w-3xl overflow-hidden rounded-xl">
            <WelcomePlayer />
          </div>
        )}
        <div className="about-guide">
          <nav aria-label={lt ? "Turinys" : "Contents"}>
            {about.sections.map(({ heading }, i) => (
              <a key={ids[i]} href={`#${ids[i]}`}>
                <span aria-hidden="true">0{i + 1}</span>{heading}
              </a>
            ))}
          </nav>
          <div>
            {about.sections.map((section, index) => (
              <section key={ids[index]} id={ids[index]}>
                <h2>{section.heading}</h2>
                {section.items.map((item, i) => (
                  <p key={i}>{typeof item === "string" ? item : item(meta)}</p>
                ))}
              </section>
            ))}
            <a className="about-code" href={REPOSITORY} target="_blank" rel="noopener noreferrer">
              {lt ? "Programos kodas" : "Source code"} · GitHub ↗
            </a>
          </div>
        </div>
      </main>
    </div>
  );
}
