import { Component, type ErrorInfo, type ReactNode, StrictMode, Suspense, lazy } from "react";
import { createRoot } from "react-dom/client";
import { AccountProvider } from "./account";
import App from "./App";
import { LangProvider } from "./i18n";
import { broke, pageOf, startTracking, track } from "./track";
import "./index.css";

const AboutPage = lazy(() => import("./AboutPage"));
const AdminPage = lazy(() => import("./AdminPage"));
const AnswerPage = lazy(() => import("./AnswerPage"));
const InterviewsPage = lazy(() => import("./Interviews").then((m) => ({ default: m.InterviewsPage })));
const MpPage = lazy(() => import("./RecordPages").then((m) => ({ default: m.MpPage })));
const VotePage = lazy(() => import("./RecordPages").then((m) => ({ default: m.VotePage })));
const Parties = lazy(() => import("./Parties"));
const PartyPage = lazy(() => import("./PartyPage"));
const ReviewPage = lazy(() => import("./Review"));
const BulkPage = lazy(() => import("./Bulk"));

class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(error: Error, info: ErrorInfo) {
    broke();
    console.error("Seimoteka render error:", error, info.componentStack);
  }
  render() {
    if (this.state.failed) {
      return (
        <main className="mx-auto max-w-xl px-6 py-12 text-center">
          <h1 className="text-lg font-medium">Nepavyko atidaryti puslapio</h1>
          <p className="mt-2 text-sm text-gray-600">
            Įvyko klaida. Pabandykite perkrauti puslapį arba grįžti į pradžią.
          </p>
          <p className="mt-4">
            <a href="/" className="underline">
              Pradžia
            </a>
          </p>
        </main>
      );
    }
    return this.props.children;
  }
}

// ?t=<turn id> is one answer's own page, ?v=<vote id> a vote, ?mp=<MP id> an
// MP's profile, ?p=apie the page on how it works, ?p=admin the
// operator's statistics, ?p=interviu the reviewed interviews, ?interview=<video
// id> a legacy link into the same list, ?p=review the operator's review of their voices,
// ?p=bulk naming voices automatically in bulk; anything
// else is the chat.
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
) : params.get("p") === "interviu" || params.has("interview") ? (
  <InterviewsPage />
) : params.get("p") === "review" ? (
  <ReviewPage video={params.get("video")} />
) : params.get("p") === "bulk" ? (
  <BulkPage />
) : params.get("p") === "admin" ? (
  <AdminPage />
) : (
  <App />
);

const routeTitle: Record<string, string> = {
  answer: "Seimoteka — Atsakymas",
  vote: "Seimoteka — Balsavimas",
  mp: "Seimoteka — Seimo narys",
  parties: "Seimoteka — Partijos",
  party: "Seimoteka — Partija",
  about: "Seimoteka — Apie",
  interviews: "Seimoteka — Interviu",
  interview: "Seimoteka — Interviu",
  admin: "Seimoteka — Administravimas",
};
const currentPage = pageOf(window.location.search).page;
document.title = routeTitle[currentPage] ?? "Seimoteka";

startTracking();
// The chat moves between its start page and a conversation, so it counts itself.
if (!["home", "chat"].includes(currentPage)) track();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>
      <LangProvider>
        <AccountProvider>
          <Suspense fallback={null}>{page}</Suspense>
        </AccountProvider>
      </LangProvider>
    </ErrorBoundary>
  </StrictMode>,
);
