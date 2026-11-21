import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import AnswerPage from "./AnswerPage";
import App from "./App";
import "./index.css";

// ?t=<turn id> is one answer's own page; anything else is the chat.
const answer = new URLSearchParams(window.location.search).get("t");

createRoot(document.getElementById("root")!).render(
  <StrictMode>{answer ? <AnswerPage id={answer} /> : <App />}</StrictMode>,
);
