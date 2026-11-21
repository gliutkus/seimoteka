import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import AboutPage from "./AboutPage";
import AnswerPage from "./AnswerPage";
import App from "./App";
import { LangProvider } from "./i18n";
import "./index.css";

// ?t=<turn id> is one answer's own page, ?p=apie the page on how it works;
// anything else is the chat.
const params = new URLSearchParams(window.location.search);
const answer = params.get("t");
const page = answer ? <AnswerPage id={answer} /> : params.get("p") === "apie" ? <AboutPage /> : <App />;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <LangProvider>{page}</LangProvider>
  </StrictMode>,
);
