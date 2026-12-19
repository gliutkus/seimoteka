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
import { LanguageSwitch, useLang, usageLine } from "./i18n";
import { EXAMPLES } from "./labels";
import { apply, asked, type Refusal, refusal, stored, type Turn, type TurnError } from "./turn";
import Daily from "./Daily";
import { TurnView } from "./TurnView";

// The conversation's id is kept in the address (?c=…), so a reload or a copied
// link shows the same conversation. It is created with the first question, not
// on every visit.
function conversationInUrl(): string | null {
  return new URLSearchParams(window.location.search).get("c");
}

function setConversationInUrl(id: string | null) {
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("c", id);
  else url.searchParams.delete("c");
  window.history.replaceState(null, "", url);
}

export default function App() {
  const { t, lang } = useLang();
  const [conversationId, setConversationId] = useState<string | null>(conversationInUrl);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<"failedToStart" | Refusal | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    getMeta().then(setMeta, () => setProblem("failedToStart"));
    const id = conversationInUrl();
    if (!id) return;
    getConversation(id).then(
      (conversation) => setTurns(conversation.turns.map(stored)),
      (error) => {
        // An unknown or deleted conversation: start afresh.
        if (error instanceof ApiError && (error.status === 404 || error.status === 422)) {
          setConversationId(null);
          setConversationInUrl(null);
        } else setProblem("failedToStart");
      },
    );
  }, []);

  useEffect(() => {
    if (turns.length) bottom.current?.scrollIntoView({ block: "end" });
  }, [turns]);

  const updateLast = (change: (turn: Turn) => Turn) =>
    setTurns((all) => [...all.slice(0, -1), change(all[all.length - 1])]);

  async function ask(text: string) {
    const question = text.trim();
    if (!question || busy) return;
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
    try {
      await askQuestion(id, question, (e) => updateLast((turn) => apply(turn, e)));
      updateLast(stop("cutOff"));
    } catch (error) {
      const why = !(error instanceof ApiError)
        ? "cutOff"
        : refusal(error.message) ?? (error.status === 422 ? "rejected" : "failed");
      updateLast(stop(why));
    } finally {
      setBusy(false);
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
    setConversationId(null);
    setConversationInUrl(null);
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

  const home = !conversationId && !turns.length;
  return (
    <div className={home ? "home" : "chat-shell mx-auto flex min-h-screen max-w-3xl flex-col px-4"}>
      <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2 py-6">
        <h1 className="text-2xl font-semibold"><a href="/" className="flex items-center gap-2 tracking-tight"><span className="vote-mark" aria-hidden="true"/>{t.text.title}</a></h1>
        <nav className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
          <a href="?list=">{lang === "lt" ? "Partijos" : "Parties"}</a>
          {home && <button type="button" onClick={() => box.current?.focus()}>{t.text.askYourOwn}</button>}
          {conversationId && answeredAny && (
            <>
              <a className="text-blue-700 underline" href={exportUrl(conversationId, "md")}>
                {t.text.download} (Markdown)
              </a>
              <a className="text-blue-700 underline" href={exportUrl(conversationId, "json")}>
                JSON
              </a>
            </>
          )}
          {turns.length > 0 && (
            <button type="button" onClick={restart} disabled={busy} className="text-blue-700 underline disabled:opacity-50">
              {t.text.newConversation}
            </button>
          )}
          <a className="text-blue-700 underline" href="?p=apie">
            {t.text.about}
          </a>
          <LanguageSwitch />
        </nav>
      </header>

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
                    onClick={() => void ask(example.question)}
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
        {problem && (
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
            placeholder={home ? t.text.placeholder : lang === "lt" ? "Tęskite pokalbį…" : "Ask a follow-up…"}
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
        <p className="text-xs text-gray-500">
          {meta && `${meta.model}${meta.last_vote ? ` · ${t.text.lastVote}: ${meta.last_vote}` : ""}`}
          {totals.model_calls > 0 && ` · ${usageLine(t, totals)}`}
        </p>
      </footer>
    </div>
  );
}
