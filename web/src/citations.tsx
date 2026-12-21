// A citation in an answer shows what it cites: the passage or the vote that a
// tool returned under that link. It opens on hover and on keyboard focus, and the
// small button beside it opens it on a phone and for screen readers. The
// preview is built only from the turn's own tool results, the same rows the
// server checked the link against.
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { useLang } from "./i18n";
import type { Labels } from "./labels";
import type { ProcessEvent } from "./turn";

export interface Preview {
  title: string;
  detail: string;
  text?: string;
  page?: string; // this app's page for it: a vote's, with every member's choice
}

// Who speaks in a passage, marked when the voice matcher named them and no person
// listened (the loader writes that beside the passage's times).
export function speakerOf(p: { speaker_name?: unknown; section?: unknown }, t: Labels): string {
  const name = typeof p.speaker_name === "string" ? p.speaker_name : "";
  const byVoice = typeof p.section === "string" && p.section.endsWith("(atpažinta pagal balsą)");
  return name && byVoice ? `${name} (${t.byVoice})` : name;
}

// One form for a URL however it was written: the answer's Markdown and the tool
// result may differ in percent-encoding.
export function urlKey(url: string): string {
  try {
    return new URL(url).href;
  } catch {
    return url;
  }
}

type Row = Record<string, unknown>;
const s = (v: unknown) => (v === null || v === undefined ? "" : String(v));
const join = (...parts: unknown[]) => parts.map(s).filter(Boolean).join(" · ");

/** What each link a turn's tools returned points at, keyed by urlKey. */
export function previews(events: ProcessEvent[], t: Labels): Map<string, Preview[]> {
  const found = new Map<string, Preview[]>();
  const add = (url: unknown, preview: Preview) => {
    if (typeof url !== "string" || !/^https?:\/\//.test(url)) return;
    const key = urlKey(url);
    found.set(key, [...(found.get(key) ?? []), preview]);
  };
  for (const event of events) {
    if (event.type !== "tool_result" || !event.artifact) continue;
    const data = event.artifact as Row;
    // Cohesion results use votes for a count, not a list of roll calls.
    for (const vote of Array.isArray(data.votes) ? data.votes : []) {
      const choice = vote.choice ? `${s(data.mp)}: ${t.choices[s(vote.choice)] ?? s(vote.choice)}` : "";
      add(vote.source, {
        title: s(vote.subject),
        detail: join(s(vote.voted_at).slice(0, 16).replace("T", " "), vote.stage, vote.result, choice),
        page: typeof vote.vote_id === "number" ? `?v=${vote.vote_id}` : undefined,
      });
    }
    for (const p of (data.passages as Row[] | undefined) ?? []) {
      add(p.source_url, {
        title: join(t.docTypes[s(p.doc_type)] ?? p.doc_type, p.title),
        detail: join(p.doc_date, speakerOf(p, t) || p.section),
        text: s(p.content),
      });
    }
  }
  return found;
}

const WIDTH = 320;
const SHOWN = 3; // passages shown for one link; a sitting's transcript can have many

export function CitedLink({ href, previews, children }: { href: string; previews: Preview[]; children: ReactNode }) {
  const { t } = useLang();
  const [open, setOpen] = useState<"hover" | "pinned" | null>(null);
  const [place, setPlace] = useState({ top: 0, left: 0 });
  const anchor = useRef<HTMLSpanElement>(null);
  const id = useId();

  const show = (how: "hover" | "pinned") => {
    const box = anchor.current?.getBoundingClientRect();
    if (box) {
      const width = Math.min(WIDTH, window.innerWidth - 16);
      setPlace({ top: box.bottom + 4, left: Math.max(8, Math.min(box.left, window.innerWidth - width - 8)) });
    }
    setOpen((now) => (now === "pinned" ? now : how));
  };
  const hide = () => setOpen((now) => (now === "pinned" ? now : null));

  useEffect(() => {
    if (!open) return;
    const close = () => setOpen(null);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close();
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <span
      ref={anchor}
      onMouseEnter={() => show("hover")}
      onMouseLeave={hide}
      onBlur={(e) => {
        if (!anchor.current?.contains(e.relatedTarget as Node | null)) hide();
      }}
    >
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        className="text-blue-700 underline"
        onFocus={() => show("hover")}
      >
        {children}
      </a>
      <button
        type="button"
        aria-label={t.text.preview}
        aria-expanded={open !== null}
        aria-controls={id}
        onClick={() => (open === "pinned" ? setOpen(null) : show("pinned"))}
        className="ml-0.5 inline-flex h-4 w-4 items-center justify-center rounded-full border border-blue-700 align-super text-[10px] leading-none text-blue-700"
      >
        i
      </button>
      {open && (
        <span
          id={id}
          role="region"
          aria-label={t.text.preview}
          style={{ position: "fixed", top: place.top, left: place.left, width: Math.min(WIDTH, window.innerWidth - 16) }}
          className="z-20 block max-h-72 space-y-2 overflow-y-auto rounded-lg border border-gray-200 bg-white p-3 text-xs shadow-lg"
        >
          {previews.slice(0, SHOWN).map((p, i) => (
            <span key={i} className="block space-y-1">
              <span className="block font-medium text-gray-900">{p.title}</span>
              <span className="block text-gray-500">{p.detail}</span>
              {p.text && <span className="block whitespace-pre-wrap text-gray-800">{clip(p.text)}</span>}
              {p.page && (
                <a href={p.page} className="block font-medium text-blue-700 underline">
                  {t.record.open}
                </a>
              )}
            </span>
          ))}
          {previews.length > SHOWN && <span className="block text-gray-500">+{previews.length - SHOWN}</span>}
        </span>
      )}
    </span>
  );
}

function clip(text: string, limit = 500): string {
  return text.length > limit ? `${text.slice(0, limit).trimEnd()}…` : text;
}
