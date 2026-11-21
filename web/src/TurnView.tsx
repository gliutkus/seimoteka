import { useMemo } from "react";
import Markdown from "react-markdown";
import { CitedLink, type Preview, previews, urlKey } from "./citations";
import { useLang, usageLine } from "./i18n";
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
            const found = href ? cited.get(urlKey(href)) : undefined;
            if (href && found) {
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
      const notice = t.notices[event.type];
      return notice ? <li className={notice.warning ? "text-amber-800" : "text-gray-600"}>{notice.text}</li> : null;
    }
  }
}

// Notices that change what the user sees are shown next to the answer, not
// only in the search details.
const SHOWN = new Set(["truncated", "over_budget", "validation_error", "ungrounded", "searched_for_model"]);

export function TurnView({ turn, linked = true }: { turn: Turn; linked?: boolean }) {
  const { t } = useLang();
  const shown = turn.events.filter((e) => SHOWN.has(e.type));
  const cited = useMemo(() => previews(turn.events, t), [turn.events, t]);
  return (
    <article className="space-y-3" data-testid="turn" aria-busy={turn.pending}>
      <h2 className="sr-only">{t.text.you}</h2>
      <p className="ml-auto w-fit max-w-[85%] whitespace-pre-wrap rounded-2xl bg-gray-100 px-4 py-2">{turn.question}</p>
      <section aria-label={t.text.assistant} className="space-y-3 rounded-2xl border border-gray-200 bg-white p-4">
        {turn.events.length > 0 && (
          <details open={turn.pending} className="text-sm">
            <summary className="cursor-pointer text-gray-600">{turn.pending ? t.text.searching : t.text.howSearched}</summary>
            <ul className="mt-2 space-y-1">
              {turn.events.map((event, i) => (
                <Step key={i} event={event} />
              ))}
            </ul>
          </details>
        )}
        {turn.pending && turn.events.length === 0 && (
          <p role="status" className="text-sm text-gray-600">
            {t.text.searching}
          </p>
        )}
        {shown.map((event, i) => (
          <p key={i} role="status" className={`text-sm ${t.notices[event.type]?.warning ? "text-amber-800" : "text-gray-600"}`}>
            {t.notices[event.type]?.text}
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
        {turn.sources.length > 0 && (
          <details className="text-sm">
            <summary className="cursor-pointer text-gray-600">
              {t.text.sources} ({turn.sources.length})
            </summary>
            <ul className="mt-2 list-disc space-y-1 pl-5">
              {turn.sources.map((source) => (
                <li key={source.url}>
                  <a href={source.url} target="_blank" rel="noopener noreferrer" className="text-blue-700 underline">
                    {source.label}
                  </a>
                </li>
              ))}
            </ul>
          </details>
        )}
        <p className="flex flex-wrap gap-x-3 text-xs text-gray-500">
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
