import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";
import {
  ApiError,
  askQuestion,
  exportUrl,
  getConversation,
  getMeta,
  type Meta,
  newConversation,
} from "./api/client";
import { FreeLeft, useAccount } from "./account";
import SiteHeader from "./SiteHeader";
import { useLang, usageLine } from "./i18n";
import { EXAMPLES } from "./labels";
import { apply, asked, type Refusal, refusal, stored, type Turn, type TurnError } from "./turn";
import Daily from "./Daily";
import { TurnView } from "./TurnView";
import { happened, track } from "./track";
import WelcomeVideo from "./WelcomeVideo";

// The conversation's id is kept in the address (?c=…), so a reload or a copied
// link shows the same conversation. It is created with the first question, not
// on every visit.
function conversationInUrl(): string | null {
  return new URLSearchParams(window.location.search).get("c");
}

function setConversationInUrl(id: string | null) {
  const url = new URL(window.location.href);
  url.searchParams.delete("chat");
  if (id) url.searchParams.set("c", id);
  else {
    url.searchParams.delete("c");
    url.searchParams.set("chat", "1");
  }
  window.history.replaceState(null, "", url);
}

// The question being typed survives a reload and a trip to a sign-in page.
// Storage can be blocked, so every use of it is allowed to fail.
function keptDraft(): string {
  try {
    return window.sessionStorage.getItem("draft") ?? "";
  } catch {
    return "";
  }
}

export default function App() {
  const { t, lang } = useLang();
  const [chatOnly, setChatOnly] = useState(() => new URLSearchParams(location.search).has("chat"));
  const [conversationId, setConversationId] = useState<string | null>(conversationInUrl);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [draft, setDraft] = useState(keptDraft);
  const { account, refresh, signIn } = useAccount();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<"failedToStart" | Refusal | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);

  function openChat() {
    window.history.pushState(null, "", "?chat=1");
    setChatOnly(true);
    box.current?.focus();
    window.scrollTo(0, 0);
  }

  useEffect(() => {
    function navigate() {
      if (conversationInUrl() !== conversationId) {
        window.location.reload();
        return;
      }
      setChatOnly(new URLSearchParams(location.search).has("chat"));
    }
    window.addEventListener("popstate", navigate);
    return () => window.removeEventListener("popstate", navigate);
  }, [conversationId]);

  useEffect(() => {
    if (chatOnly) box.current?.focus();
  }, [chatOnly]);

  useEffect(() => {
    let cancelled = false;
    getMeta().then(
      (found) => {
        if (!cancelled) setMeta(found);
      },
      () => {
        if (!cancelled) setProblem("failedToStart");
      },
    );
    const id = conversationInUrl();
    if (!id) return () => {
      cancelled = true;
    };
    getConversation(id).then(
      (conversation) => {
        if (!cancelled) setTurns(conversation.turns.map(stored));
      },
      (error) => {
        if (cancelled) return;
        // An unknown or deleted conversation: start afresh.
        if (error instanceof ApiError && (error.status === 404 || error.status === 422)) {
          setConversationId(null);
          setConversationInUrl(null);
          setChatOnly(true);
        } else setProblem("failedToStart");
      },
    );
    return () => {
      cancelled = true;
    };
  }, []);

  const streamAbort = useRef<AbortController | null>(null);
  useEffect(() => () => streamAbort.current?.abort(), []);

  useEffect(() => {
    if (!turns.length) return;
    const nearBottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 180;
    if (nearBottom) bottom.current?.scrollIntoView({ block: "end" });
  }, [turns]);

  useEffect(() => {
    try {
      window.sessionStorage.setItem("draft", draft);
    } catch {
      // the question is kept in this page only
    }
  }, [draft]);

  const updateLast = (change: (turn: Turn) => Turn) =>
    setTurns((all) => (all.length ? [...all.slice(0, -1), change(all[all.length - 1])] : all));

  async function ask(text: string) {
    const question = text.trim();
    if (!question || busy) return;
    if (account?.free_left === 0) {
      setDraft(question);
      signIn();
      return;
    }
    setBusy(true);
    setProblem(null);
    let id = conversationId;
    try {
      if (!id) {
        id = (await newConversation()).id;
        setConversationId(id);
        setConversationInUrl(id);
      }
    } catch (error) {
      setProblem((error instanceof ApiError && refusal(error.message)) || "failedToStart");
      setBusy(false);
      return;
    }
    // A stream that ends without "sources" or "error" was cut off.
    const stop = (error: TurnError) => (turn: Turn) =>
      turn.pending ? { ...turn, pending: false, error, preview: "" } : turn;
    setDraft("");
    setTurns((all) => [...all, asked(question)]);
    const controller = new AbortController();
    streamAbort.current = controller;
    try {
      await askQuestion(id, question, (e) => updateLast((turn) => apply(turn, e)), controller.signal);
      updateLast(stop("cutOff"));
    } catch (error) {
      if (controller.signal.aborted) return;
      const why = !(error instanceof ApiError)
        ? "cutOff"
        : refusal(error.message) ?? (error.status === 422 ? "rejected" : "failed");
      if (why === "signIn") {
        // Not asked: back in the box, to send once signed in.
        setTurns((all) => all.slice(0, -1));
        setDraft(question);
        setProblem(why);
        signIn();
      } else updateLast(stop(why));
    } finally {
      if (streamAbort.current === controller) streamAbort.current = null;
      setBusy(false);
      void refresh();
      box.current?.focus();
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void ask(draft);
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void ask(draft);
    }
  }

  function restart() {
    streamAbort.current?.abort();
    streamAbort.current = null;
    setBusy(false);
    setProblem(null);
    setDraft("");
    setConversationId(null);
    setConversationInUrl(null);
    setChatOnly(true);
    setTurns([]);
    box.current?.focus();
  }

  const totals = turns.reduce(
    (sum, turn) =>
      turn.usage
        ? {
            model_calls: sum.model_calls + turn.usage.model_calls,
            input_tokens: sum.input_tokens + turn.usage.input_tokens,
            output_tokens: sum.output_tokens + turn.usage.output_tokens,
            cost_usd: sum.cost_usd + turn.usage.cost_usd,
          }
        : sum,
    { model_calls: 0, input_tokens: 0, output_tokens: 0, cost_usd: 0 },
  );
  const answeredAny = turns.some((turn) => !turn.pending);

  const home = !chatOnly && !conversationId && !turns.length;
  useEffect(() => track(home ? "home" : "chat"), [home]);
  return (
    <div className={home ? "home" : "chat-shell mx-auto flex min-h-dvh max-w-[1200px] flex-col px-4"}>
      <SiteHeader heading>
        <a href="?list=">{lang === "lt" ? "Partijos" : "Parties"}</a>
        <a href="?p=interviu">{lang === "lt" ? "Interviu" : "Interviews"}</a>
        {home && <button type="button" onClick={openChat}>{t.text.askYourOwn}</button>}
        {conversationId && answeredAny && (
          <>
            <a href={exportUrl(conversationId, "md")}>
              {t.text.download} (Markdown)
            </a>
            <a href={exportUrl(conversationId, "json")}>
              JSON
            </a>
          </>
        )}
        {turns.length > 0 && (
          <button type="button" onClick={restart} disabled={busy} className="disabled:opacity-50">
            {t.text.newConversation}
          </button>
        )}
        <a href="?p=apie">
          {t.text.about}
        </a>
      </SiteHeader>

      <main className="flex-1 space-y-8 pb-8">
        {home && <Daily />}
        {turns.length === 0 && (
          <section className="space-y-4 text-gray-700">
            <p>{t.text.intro}</p>
            <p className="text-sm text-gray-500">{t.text.sourcesNote}</p>
            <h2 className="pt-2 text-sm font-medium text-gray-900">{t.text.tryOne}</h2>
            <ul className="grid gap-2 sm:grid-cols-2">
              {EXAMPLES.map((example) => (
                <li key={example.question}>
                  <button
                    type="button"
                    onClick={() => {
                      happened("action", "example_asked");
                      void ask(example.question);
                    }}
                    disabled={busy}
                    className="h-full w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-left hover:border-blue-600 focus:border-blue-600 focus:outline-none disabled:opacity-50"
                  >
                    {lang === "lt" ? (
                      <span className="block">{example.question}</span>
                    ) : (
                      <>
                        <span className="block">{example.gloss}</span>
                        <span lang="lt" className="mt-1 block text-xs text-gray-500">
                          {example.question}
                        </span>
                      </>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {turns.map((turn, i) => (
          // turns are only ever appended, so the index is stable
          <TurnView key={i} turn={turn} />
        ))}
        {problem && !(problem === "signIn" && account?.signed_in) && (
          <p role="alert" className="text-red-700">
            {t.text[problem]}
          </p>
        )}
        <div ref={bottom} />
      </main>

      <footer className="sticky bottom-0 space-y-2 bg-white pb-4 pt-2">
        <form onSubmit={submit} className="flex items-end gap-2">
          <label htmlFor="question" className="sr-only">
            {t.text.placeholder}
          </label>
          <textarea
            id="question"
            ref={box}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={onKeyDown}
            maxLength={meta?.max_question ?? 1000}
            rows={2}
            placeholder={!turns.length ? t.text.placeholder : lang === "lt" ? "Tęskite pokalbį…" : "Ask a follow-up…"}
            className="flex-1 resize-none rounded-xl border border-gray-300 px-3 py-2 focus:border-blue-600 focus:outline-none"
          />
          <button
            type="submit"
            disabled={busy || !draft.trim()}
            className="rounded-xl bg-blue-700 px-4 py-2 font-medium text-white disabled:opacity-50"
          >
            {t.text.ask}
          </button>
        </form>
        <FreeLeft />
        <p className="text-xs text-gray-500">
          {meta && `${meta.model}${meta.last_vote ? ` · ${t.text.lastVote}: ${meta.last_vote}` : ""}`}
          {totals.model_calls > 0 && ` · ${usageLine(t, totals)}`}
        </p>
      </footer>
      <WelcomeVideo home={home} />
    </div>
  );
}
