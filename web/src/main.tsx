import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { AccountProvider } from "./account";
import AboutPage from "./AboutPage";
import AdminPage from "./AdminPage";
import AnswerPage from "./AnswerPage";
import { MpPage, VotePage } from "./RecordPages";
import Parties from "./Parties";
import PartyPage from "./PartyPage";
import App from "./App";
import { LangProvider } from "./i18n";
import { pageOf, startTracking, track } from "./track";
import "./index.css";

// ?t=<turn id> is one answer's own page, ?v=<vote id> a vote, ?mp=<MP id> an
// MP's profile, ?p=apie the page on how it works, ?p=admin the
// operator's statistics; anything else is the chat.
const params = new URLSearchParams(window.location.search);
const answer = params.get("t");
const vote = Number(params.get("v"));
const mp = Number(params.get("mp"));
const page = answer ? (
  <AnswerPage id={answer} />
) : Number.isInteger(vote) && vote !== 0 ? (
  <VotePage id={vote} />
) : Number.isInteger(mp) && mp > 0 ? (
  <MpPage id={mp} />
) : params.has("list") ? (
  <Parties id={Number(params.get("list"))} />
) : params.has("party") ? (
  <PartyPage params={params} />
) : params.get("p") === "apie" ? (
  <AboutPage />
) : params.get("p") === "admin" ? (
  <AdminPage />
) : (
  <App />
);

startTracking();
// The chat moves between its start page and a conversation, so it counts itself.
if (!["home", "chat"].includes(pageOf(window.location.search).page)) track();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <LangProvider>
      <AccountProvider>{page}</AccountProvider>
    </LangProvider>
  </StrictMode>,
);
