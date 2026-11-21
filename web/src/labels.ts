// The interface's words, in Lithuanian, as the Streamlit app (app.py) has them.

export const TOOLS: Record<string, string> = {
  voting_record: "Seimo nario balsavimai",
  find_votes: "Balsavimai pagal klausimą",
  voting_agreement: "Dviejų Seimo narių balsavimų sutapimas",
  fraction_cohesion: "Frakcijos vieningumas",
  programme_votes: "Partijos programa ir jos iškeltų Seimo narių balsavimai",
  search_documents: "Paieška dokumentuose",
};

export const ROUTES: Record<string, string> = {
  votes: "balsavimų įrankiai",
  documents: "dokumentų paieška",
  both: "balsavimų įrankiai ir dokumentų paieška",
  unsure: "visi įrankiai",
};

// What each status event means, said to the user. "warning" ones mean the
// model's answer was withheld or cut.
export const NOTICES: Record<string, { text: string; warning?: boolean }> = {
  plan_error: { text: "Klausimo analizė nepavyko, todėl siūlomi visi įrankiai." },
  guard: { text: "Atsakyta be kalbos modelio: klausimą sustabdė saugiklis." },
  clarify: {
    text: "Pavardė tinka keliems Seimo nariams: klausimas sudarytas iš Seimo narių sąrašo, ne kalbos modelio.",
  },
  searched_for_model: {
    text: "Modelis atsakė nepaieškojęs Seimo įraše, todėl jo atsakymas atmestas, o dokumentų paieška paleista su jūsų klausimu.",
  },
  recite: {
    text: "Atsakyme nebuvo nuorodų į šaltinius: modelio paprašyta jį perrašyti su nuorodomis. Perrašytas atsakymas tikrinamas taip pat.",
  },
  truncated: {
    text: "Atsakymas nutrūko, nes buvo per ilgas. Visi rasti duomenys pateikti lentelėse.",
    warning: true,
  },
  over_budget: {
    text: "Klausimui atsakyti prireikė daugiau paieškų, nei leidžiama vienam atsakymui, todėl modelio atsakymas nerodomas.",
    warning: true,
  },
  validation_error: { text: "Atsakymas neatitiko šaltinių patikros, todėl nerodomas.", warning: true },
  ungrounded: { text: "Nė vienas įrankis negrąžino duomenų, todėl modelio atsakymas nerodomas.", warning: true },
};

export const TEXT = {
  title: "Seimoteka",
  intro:
    "Klauskite, kaip balsavo Seimo nariai ir frakcijos, ką jie sakė posėdžiuose ir interviu, ką numato teisės aktų projektai, ką partijos žadėjo rinkimuose ir kokios išvados priimtos dėl Seimo narių.",
  sourcesNote:
    "Atsakymai tik iš oficialių šaltinių, su nuorodomis į juos. Jei šaltiniai to nerodo, taip ir pasakoma.",
  placeholder: "Jūsų klausimas",
  ask: "Klausti",
  searching: "Ieškoma Seimo įraše…",
  howSearched: "Kaip ieškota",
  analysis: "Klausimo analizė",
  sources: "Šaltiniai",
  newConversation: "Naujas pokalbis",
  download: "Atsisiųsti",
  cutOff: "Ryšys nutrūko, atsakymas negautas. Bandykite dar kartą.",
  failedToStart: "Nepavyko pradėti pokalbio. Ar veikia API?",
  lastVote: "Paskutinis balsavimas duomenyse",
};

export function usageLine(usage: { model_calls: number; input_tokens: number; output_tokens: number; cost_usd: number }) {
  const n = (x: number) => x.toLocaleString("lt-LT");
  return `Užklausų modeliui: ${usage.model_calls} · žetonų: ${n(usage.input_tokens)} + ${n(usage.output_tokens)} · kaina: $${usage.cost_usd.toFixed(4)}`;
}
