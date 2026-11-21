// The interface's words, in Lithuanian.

export const TOOLS: Record<string, string> = {
  voting_record: "Seimo nario balsavimai",
  find_votes: "Balsavimai pagal klausimą",
  voting_agreement: "Dviejų Seimo narių balsavimų sutapimas",
  fraction_cohesion: "Frakcijos vieningumas",
  programme_votes: "Partijos programa ir jos iškeltų Seimo narių balsavimai",
  search_documents: "Paieška dokumentuose",
};

export const CHOICES: Record<string, string> = {
  uz: "už",
  pries: "prieš",
  susilaike: "susilaikė",
  nebalsavo: "nebalsavo",
  a: "už formuluotę A",
  b: "už formuluotę B",
};

// rag/conversation.py DOC_TYPES
export const DOC_TYPES: Record<string, string> = {
  stenogram: "Posėdžio stenograma",
  programme: "Rinkimų programa",
  vtek: "VTEK sprendimas",
  ethics: "Etikos ir procedūrų komisijos išvada",
  bill: "Teisės akto projektas",
  youtube_interview: "YouTube interviu",
};

// Headers and captions of the tool results (results.tsx).
export const RESULTS = {
  source: "Šaltinis",
  vote: "balsavimas",
  open: "atverti",
  time: "Laikas",
  subject: "Klausimas",
  stage: "Stadija",
  motion: "Formuluotė",
  choice: "Balsas",
  fractionThen: "Frakcija tuo metu",
  result: "Rezultatas",
  forA: "Už / A",
  againstB: "Prieš / B",
  for: "Už",
  against: "Prieš",
  abstained: "Susilaikė",
  forA2: "Už A",
  forB: "Už B",
  didNotVote: "Nebalsavo",
  listed: "Sąraše",
  votes: "Balsavimai",
  votesFound: "balsavimų rasta",
  votesFoundCap: "Balsavimų rasta:",
  newestShown: "lentelėje naujausi",
  nominated: "2024 m. rinkimuose iškelta Seimo narių:",
  agreement: "Balsavimų sutapimas",
  mp: "Seimo narys",
  otherMp: "Kitas Seimo narys",
  bothVoted: "Abu balsavo",
  same: "Vienodai",
  different: "Skirtingai",
  onlyOne: "Balsavo tik vienas",
  agreementShare: "Sutapimas",
  cohesion: "Frakcijos vieningumas",
  fraction: "Frakcija",
  votesCounted: "Balsavimai",
  cohesionShare: "Vieningumas",
  unanimous: "Vienbalsiai",
  participation: "Dalyvavimas",
  period: "Laikotarpis",
  termStart: "kadencijos pradžia",
  latestVote: "paskutinis balsavimas duomenyse",
  outsideDates: "Nurodytu laikotarpiu balsavimų nerasta. Kitomis dienomis rasta: ",
  passages: "Rastos ištraukos",
  docType: "Dokumentas",
  title: "Pavadinimas",
  date: "Data",
  speaker: "Kalbėtojas",
  foundBy: "Rasta pagal",
  byQuery: "užklausa",
  byRewrite: "formuluotė",
  bm25: "BM25 vieta",
  dense: "Vektorinė vieta",
  rrf: "RRF balas",
  alsoSearched: "Ieškota ir taip, įrašo žodžiais:",
  noPassages: "Ištraukų nerasta.",
  rankingNote:
    "Kiekviena formuluotė ieškoma sujungus pilnateksčio (BM25) ir vektorinio artumo vietas, o formuluočių rikiavimai sujungiami RRF balu. BM25 ir vektorinė vieta rodomos pagal pačią užklausą; tuščia vieta: ištrauka nepateko tarp tos paieškos geriausių.",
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
  permalink: "Nuoroda į šį atsakymą",
  oneAnswer: "Vienas atsakymas iš pokalbio. Kiti pokalbio klausimai nerodomi.",
  askYourOwn: "Užduoti savo klausimą",
  noSuchAnswer: "Tokio atsakymo nėra.",
};

export function usageLine(usage: { model_calls: number; input_tokens: number; output_tokens: number; cost_usd: number }) {
  const n = (x: number) => x.toLocaleString("lt-LT");
  return `Užklausų modeliui: ${usage.model_calls} · žetonų: ${n(usage.input_tokens)} + ${n(usage.output_tokens)} · kaina: $${usage.cost_usd.toFixed(4)}`;
}
