import { useState } from "react";
import type { Source } from "./api/client";
import { type Preview, urlKey } from "./citations";
import { useLang } from "./i18n";
import { happened } from "./track";

// Only show evidence retrieved in this turn. Multiple passages can point to
// the same sitting, so a reader can page through every match at that URL.
function SourceRow({ source, items, index }: { source: Source; items: Preview[]; index: number }) {
  const { t, lang } = useLang();
  const lt = lang === "lt";
  const [selected, setSelected] = useState<number | null>(null);
  const item = selected === null ? null : items[selected];
  return (
    <li>
      <div className="source-row">
        <span className="source-number" aria-hidden="true">
          {String(index + 1).padStart(2, "0")}
        </span>
        <a href={source.url} target="_blank" rel="noopener noreferrer">
          {source.label}
          <span aria-hidden="true"> ↗</span>
        </a>
        {items.length > 0 && (
          <button type="button" aria-expanded={item != null} onClick={() => {
              if (!item) happened("action", "source_read");
              setSelected(item ? null : 0);
            }}>
            {item ? (lt ? "Suskleisti" : "Collapse") : lt ? "Skaityti" : "Read"} {item ? "−" : "+"}
          </button>
        )}
      </div>
      {item && selected !== null && (
        <div className="evidence-reader">
          {items.length > 1 && (
            <div className="reader-nav">
              <button
                type="button"
                disabled={selected === 0}
                onClick={() => setSelected(selected - 1)}
                aria-label={lt ? "Ankstesnė ištrauka" : "Previous excerpt"}
              >
                ←
              </button>
              <span aria-live="polite">
                {selected + 1} / {items.length}
              </span>
              <button
                type="button"
                disabled={selected === items.length - 1}
                onClick={() => setSelected(selected + 1)}
                aria-label={lt ? "Kita ištrauka" : "Next excerpt"}
              >
                →
              </button>
            </div>
          )}
          <h3>{item.title}</h3>
          <p>{item.detail}</p>
          {item.text && <blockquote>{item.text}</blockquote>}
          <div className="mt-4 flex flex-wrap gap-4">
            {item.page && <a href={item.page}>{t.record.open} →</a>}
            <a href={source.url} target="_blank" rel="noopener noreferrer">
              {lt ? "Atverti originalą" : "Open original"} ↗
            </a>
          </div>
        </div>
      )}
    </li>
  );
}

export function Evidence({ sources, cited }: { sources: Source[]; cited: Map<string, Preview[]> }) {
  const { t } = useLang();
  const web = sources.filter((s) => /^https?:\/\//i.test(s.url));
  if (!web.length) return null;
  return (
    <details className="evidence">
      <summary>
        {t.text.sources} ({web.length})
      </summary>
      <ol>
        {web.map((source, index) => (
          <SourceRow key={source.url} source={source} index={index} items={cited.get(urlKey(source.url)) ?? []} />
        ))}
      </ol>
    </details>
  );
}
