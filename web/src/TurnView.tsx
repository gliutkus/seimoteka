import "./chat.css";
import { Evidence } from "./Evidence";
import { useMemo } from "react";
import Markdown from "react-markdown";
import { CitedLink, type Preview, previews, urlKey } from "./citations";
import { useLang, usageLine } from "./i18n";
import LoadingLines from "./LoadingLines";
import Rate from "./Rate";
import { ToolResultView } from "./results";
import type { ProcessEvent, Turn } from "./turn";

// The answer passed the server's link checks; it is still rendered without raw
// HTML or images, and its links open in a new tab without access to this page.
// A link to something a tool returned shows it on hover, focus or tap.
function Answer({ text, cited }: { text: string; cited: Map<string, Preview[]> }) {
  return (
    <div className="answer space-y-3 leading-relaxed">
      <Markdown
        disallowedElements={["img"]}
        components={{
          a: ({ href, children }) => {
            if (!href || !/^https?:\/\//i.test(href)) {
              return <span>{children}</span>;
            }
            const found = cited.get(urlKey(href));
            if (found) {
              return (
                <CitedLink href={href} previews={found}>
                  {children}
                </CitedLink>
              );
            }
            return (
              <a href={href} target="_blank" rel="noopener noreferrer" className="text-blue-700 underline">
                {children}
              </a>
            );
          },
        }}
      >
        {text}
      </Markdown>
    </div>
  );
}

function Step({ event }: { event: ProcessEvent }) {
  const { t } = useLang();
  switch (event.type) {
    case "plan":
      return (
        <li>
          <strong>{t.text.analysis}:</strong> {t.routes[event.route] ?? event.route}
          {event.parts.length > 1 && (
            <ol className="ml-5 list-decimal">
              {event.parts.map((part, i) => (
                <li key={i}>{part}</li>
              ))}
            </ol>
          )}
        </li>
      );
    case "tool_call": {
      const args = Object.entries(event.args)
        .map(([key, value]) => `${key}=${typeof value === "string" ? value : JSON.stringify(value)}`)
        .join(", ");
      return (
        <li>
          <strong>{t.tools[event.name] ?? event.name}</strong> <code className="text-xs">{args}</code>
        </li>
      );
    }
    case "tool_error":
      return (
        <li className="text-amber-800">
          {t.tools[event.name] ?? event.name}: {event.content}
        </li>
      );
    case "tool_result":
      return (
        <li className="py-1">
          <ToolResultView name={event.name} data={event.artifact ?? {}} />
        </li>
      );
    default: {
      const notice = t.notices[noticeKey(event)];
      return notice ? <li className={notice.warning ? "text-amber-800" : "text-gray-600"}>{notice.text}</li> : null;
    }
  }
}

// A support check is said by its result: support_supported, support_unchecked ...
function noticeKey(event: ProcessEvent): string {
  return event.type === "support" ? `support_${event.status}` : event.type;
}

// Notices that change what the user sees are shown next to the answer, not
// only in the search details.
const SHOWN = new Set([
  "truncated",
  "over_budget",
  "validation_error",
  "ungrounded",
  "searched_for_model",
  "support_unchecked",
]);

export function TurnView({ turn, linked = true }: { turn: Turn; linked?: boolean }) {
  const { t, lang } = useLang();
  const shown = turn.events.filter((e) => SHOWN.has(noticeKey(e)));
  const cited = useMemo(() => previews(turn.events, t), [turn.events, t]);
  return (
    <article className="chat-turn" data-testid="turn" aria-busy={turn.pending}>
      <h2 className="sr-only">{t.text.you}</h2>
      <p className="chat-question">{turn.question}</p>
      <section aria-label={t.text.assistant} className="chat-answer">
        <div className="answer-label">
          <span className="vote-mark" aria-hidden="true" />
          Seimoteka
          <span>
            {turn.pending
              ? lang === "lt"
                ? "Ieškoma…"
                : "Searching…"
              : turn.error
                ? lang === "lt"
                  ? "Klaida"
                  : "Error"
                : lang === "lt"
                  ? "Atsakymas"
                  : "Answer"}
          </span>
        </div>
        {turn.pending && turn.events.length === 0 && (
          <p role="status" className="text-sm text-gray-600">
            {t.text.searching}
          </p>
        )}
        {shown.map((event, i) => (
          <p
            key={i}
            role="status"
            className={`text-sm ${t.notices[noticeKey(event)]?.warning ? "text-amber-800" : "text-gray-600"}`}
          >
            {t.notices[noticeKey(event)]?.text}
          </p>
        ))}
        {turn.error && (
          <p role="alert" className="text-red-700">
            {t.text[turn.error]}
          </p>
        )}
        {turn.answer !== null ? (
          <Answer text={turn.answer} cited={cited} />
        ) : (
          turn.preview && <Answer text={turn.preview} cited={cited} />
        )}
        {turn.pending && turn.answer === null && !turn.preview && (
          <LoadingLines
            dismissLabel={lang === "lt" ? "Slėpti citatą" : "Hide quote"}
          />
        )}
        <Evidence sources={turn.sources} cited={cited} />
        {turn.events.length > 0 && (
          <details open={turn.pending} className="search-log text-sm">
            <summary className="cursor-pointer text-gray-600">
              {turn.pending ? t.text.searching : t.text.howSearched}
            </summary>
            <ul className="mt-2 space-y-1">
              {turn.events.map((event, i) => (
                <Step key={i} event={event} />
              ))}
            </ul>
          </details>
        )}
        {linked && turn.id && !turn.pending && turn.answer && <Rate turn={turn.id} />}
        <p className="answer-foot flex flex-wrap justify-between gap-2 text-xs">
          {turn.usage && <span>{usageLine(t, turn.usage)}</span>}
          {linked && turn.id && !turn.pending && !turn.error && (
            <a href={`?t=${encodeURIComponent(turn.id)}`} className="text-blue-700 underline">
              {t.text.permalink}
            </a>
          )}
        </p>
      </section>
    </article>
  );
}
