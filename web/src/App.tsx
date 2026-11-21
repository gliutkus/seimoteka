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
import { TEXT, usageLine } from "./labels";
import { apply, asked, stored, type Turn } from "./turn";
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
  const [conversationId, setConversationId] = useState<string | null>(conversationInUrl);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    getMeta().then(setMeta, () => setProblem(TEXT.failedToStart));
    const id = conversationInUrl();
    if (!id) return;
    getConversation(id).then(
      (conversation) => setTurns(conversation.turns.map(stored)),
      (error) => {
        // An unknown or deleted conversation: start afresh.
        if (error instanceof ApiError && (error.status === 404 || error.status === 422)) {
          setConversationId(null);
          setConversationInUrl(null);
        } else setProblem(TEXT.failedToStart);
      },
    );
  }, []);

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [turns]);

  const updateLast = (change: (turn: Turn) => Turn) =>
    setTurns((all) => [...all.slice(0, -1), change(all[all.length - 1])]);

  async function submit(event?: FormEvent) {
    event?.preventDefault();
    const question = draft.trim();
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
    } catch {
      setProblem(TEXT.failedToStart);
      setBusy(false);
      return;
    }
    // A stream that ends without "sources" or "error" was cut off.
    const stop = (message: string) => (turn: Turn) =>
      turn.pending ? { ...turn, pending: false, error: message, preview: "" } : turn;
    setDraft("");
    setTurns((all) => [...all, asked(question)]);
    try {
      await askQuestion(id, question, (e) => updateLast((turn) => apply(turn, e)));
      updateLast(stop(TEXT.cutOff));
    } catch (error) {
      updateLast(stop(error instanceof ApiError && error.status === 422 ? error.message : TEXT.cutOff));
    } finally {
      setBusy(false);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void submit();
    }
  }

  function restart() {
    setConversationId(null);
    setConversationInUrl(null);
    setTurns([]);
  }

  const totals = turns.reduce(
    (sum, t) =>
      t.usage
        ? {
            model_calls: sum.model_calls + t.usage.model_calls,
            input_tokens: sum.input_tokens + t.usage.input_tokens,
            output_tokens: sum.output_tokens + t.usage.output_tokens,
            cost_usd: sum.cost_usd + t.usage.cost_usd,
          }
        : sum,
    { model_calls: 0, input_tokens: 0, output_tokens: 0, cost_usd: 0 },
  );
  const answeredAny = turns.some((t) => !t.pending);

  return (
    <div className="mx-auto flex min-h-screen max-w-3xl flex-col px-4">
      <header className="flex items-baseline justify-between gap-4 py-6">
        <h1 className="text-2xl font-semibold">{TEXT.title}</h1>
        <nav className="flex gap-4 text-sm">
          {conversationId && answeredAny && (
            <>
              <a className="text-blue-700 underline" href={exportUrl(conversationId, "md")}>
                {TEXT.download} (Markdown)
              </a>
              <a className="text-blue-700 underline" href={exportUrl(conversationId, "json")}>
                JSON
              </a>
            </>
          )}
          {turns.length > 0 && (
            <button type="button" onClick={restart} disabled={busy} className="text-blue-700 underline disabled:opacity-50">
              {TEXT.newConversation}
            </button>
          )}
        </nav>
      </header>

      <main className="flex-1 space-y-8 pb-8">
        {turns.length === 0 && (
          <section className="space-y-2 text-gray-700">
            <p>{TEXT.intro}</p>
            <p className="text-sm text-gray-500">{TEXT.sourcesNote}</p>
          </section>
        )}
        {turns.map((turn, i) => (
          // turns are only ever appended, so the index is stable
          <TurnView key={i} turn={turn} />
        ))}
        {problem && (
          <p role="alert" className="text-red-700">
            {problem}
          </p>
        )}
        <div ref={bottom} />
      </main>

      <footer className="sticky bottom-0 space-y-2 bg-white pb-4 pt-2">
        <form onSubmit={submit} className="flex items-end gap-2">
          <label htmlFor="question" className="sr-only">
            {TEXT.placeholder}
          </label>
          <textarea
            id="question"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={onKeyDown}
            maxLength={meta?.max_question ?? 1000}
            rows={2}
            placeholder={TEXT.placeholder}
            className="flex-1 resize-none rounded-xl border border-gray-300 px-3 py-2 focus:border-blue-600 focus:outline-none"
          />
          <button
            type="submit"
            disabled={busy || !draft.trim()}
            className="rounded-xl bg-blue-700 px-4 py-2 font-medium text-white disabled:opacity-50"
          >
            {TEXT.ask}
          </button>
        </form>
        <p className="text-xs text-gray-500">
          {meta && `${meta.model}${meta.last_vote ? ` · ${TEXT.lastVote}: ${meta.last_vote}` : ""}`}
          {totals.model_calls > 0 && ` · ${usageLine(totals)}`}
        </p>
      </footer>
    </div>
  );
}
