// An MP's card: who they are, two figures with their definitions on the
// profile, recent votes and recent speeches. It floats next to a name or a dot
// on hover and keyboard focus, and stays open when tapped or clicked, until
// Escape, a scroll or a click elsewhere. Every MP gets the same card.
import { type HTMLAttributes, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { MpPortrait } from "./MpPortrait";
import { getCard, type MpCard } from "./api/client";
import { useLang } from "./i18n";
import type { Labels } from "./labels";

export const CHOICE_COLORS: Record<string, string> = {
  uz: "#15803d",
  pries: "#dc2626",
  susilaike: "#ca8a04",
  a: "#2563eb",
  b: "#9333ea",
  nebalsavo: "#d1d5db",
};

export const percent = (share: number | null | undefined, t: Labels) =>
  share === null || share === undefined
    ? "–"
    : `${(share * 100).toLocaleString(t.locale, { maximumFractionDigits: 1 })} %`;

const WIDTH = 340;

export interface Anchor {
  left: number;
  top: number;
  bottom: number;
}

export function anchorOf(element: Element): Anchor {
  const box = element.getBoundingClientRect();
  return { left: box.left, top: box.top, bottom: box.bottom };
}

/** Where a floating panel goes: on the side of its anchor with more room,
 * never taller than that room (it scrolls inside). */
function placement(anchor: Anchor, compact: boolean) {
  const width = Math.min(WIDTH, window.innerWidth - 16);
  // Let the pointer pass directly from a chamber dot into the preview.
  const gap = compact ? 0 : 6;
  const start = compact ? anchor.left - width / 2 : anchor.left;
  const left = Math.max(8, Math.min(start, window.innerWidth - width - 8));
  const roomBelow = window.innerHeight - anchor.bottom - gap - 8;
  const roomAbove = anchor.top - gap - 8;
  return roomBelow >= roomAbove || roomBelow > 320
    ? { left, width, top: anchor.bottom + gap, maxHeight: roomBelow }
    : { left, width, bottom: window.innerHeight - anchor.top + gap, maxHeight: roomAbove };
}

export function CardBody({ id }: { id: number }) {
  const { t } = useLang();
  const r = t.record;
  const [card, setCard] = useState<MpCard | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    getCard(id).then(
      (found) => live && setCard(found),
      () => live && setFailed(true),
    );
    return () => {
      live = false;
    };
  }, [id]);
  if (failed) return <span className="block text-red-700">{r.failed}</span>;
  if (!card) return <span className="block text-gray-500">{r.loading}</span>;
  return (
    <span className="block space-y-2">
      <span className="block">
        <span className="mb-2 flex items-center gap-3">
          <MpPortrait id={id} name={card.name} />
          <span className="block text-sm font-semibold text-gray-900">{card.name}</span>
        </span>
        <span className="block text-gray-600">{card.fraction_name ?? card.fraction ?? r.noFraction}</span>
        <span className="block text-gray-500">
          {[
            card.nominated_by && `${r.nominatedBy}: ${card.nominated_by}`,
            card.elected_via === "constituency"
              ? `${r.electedConstituency}${card.constituency ? ` (${card.constituency})` : ""}`
              : card.elected_via === "list"
                ? r.electedList
                : null,
            card.terms_served && `${r.terms}: ${card.terms_served}`,
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </span>
      <span className="grid grid-cols-2 gap-2">
        <Figure label={r.withFraction} value={percent(card.figures.with_fraction, t)} detail={r.ofVotes(card.figures.same, card.figures.compared)} />
        <Figure label={r.participation} value={percent(card.figures.participation, t)} detail={r.ofVotes(card.figures.voted, card.figures.listed)} />
      </span>
      {card.votes.length > 0 && (
        <span className="block">
          <span className="block font-medium text-gray-700">{r.recentVotes}</span>
          {card.votes.map((v) => (
            <span key={v.vote_id} className="flex gap-2">
              <span className="mt-1 h-2 w-2 shrink-0 rounded-full" style={{ background: CHOICE_COLORS[v.choice] }} />
              <span className="min-w-0">
                <span className="text-gray-500">{v.voted_at.slice(0, 10)}</span>{" "}
                <span className="font-medium">{t.choices[v.choice] ?? v.choice}</span>:{" "}
                <a href={`?v=${v.vote_id}`} className="text-blue-700 underline">
                  {clip(v.subject ?? r.noSubject, 90)}
                </a>
              </span>
            </span>
          ))}
        </span>
      )}
      <Quotes label={r.recentSpeeches} items={card.speeches} />
      <Quotes label={r.recentInterviews} items={card.interviews} />
      <a href={`?mp=${card.mp_id}`} className="inline-block font-medium text-blue-700 underline">
        {r.profile}
      </a>
    </span>
  );
}

function Quotes({ label, items }: { label: string; items: MpCard["speeches"] }) {
  if (!items.length) return null;
  return (
    <span className="block">
      <span className="block font-medium text-gray-700">{label}</span>
      {items.map((s, i) => (
        <span key={i} className="block">
          <span className="text-gray-500">{s.date}</span> <span className="text-gray-800">„{clip(s.excerpt, 140)}“</span>
        </span>
      ))}
    </span>
  );
}

function Figure({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <span className="block rounded-md bg-gray-50 px-2 py-1">
      <span className="block text-gray-500">{label}</span>
      <span className="block text-base font-semibold tabular-nums text-gray-900">{value}</span>
      <span className="block text-gray-500">{detail}</span>
    </span>
  );
}

export function clip(text: string, limit: number): string {
  return text.length > limit ? `${text.slice(0, limit).trimEnd()}…` : text;
}

/** The card, floating at an anchor. Closes on Escape, scroll or resize. */
interface FloatingCardProps {
  id: number;
  anchor: Anchor;
  onClose: () => void;
  cardId?: string;
  children?: ReactNode;
  label?: string;
  events?: Pick<HTMLAttributes<HTMLSpanElement>, "onPointerEnter" | "onPointerLeave" | "onFocus">;
}

export function FloatingCard({ id, anchor, onClose, cardId, children, label, events }: FloatingCardProps) {
  const panel = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    // The page scrolling moves the anchor away; the card's own scrolling does not.
    const onScroll = (e: Event) => {
      if (e.target instanceof Node && panel.current?.contains(e.target)) return;
      // A pending scroll event from bringing a dot into view can arrive
      // after the click. Only dismiss if the anchor actually moved.
      if (children) {
        const dot = panel.current?.closest("figure")?.querySelector(`[data-mp="${id}"]`);
        if (dot && dot.getBoundingClientRect().top === anchor.top) return;
      }
      onClose();
    };
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onClose);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", onClose);
      window.removeEventListener("keydown", onKey);
    };
  }, [onClose, anchor, children, id]);
  const position = placement(anchor, Boolean(children));
  return (
    <span
      {...events}
      ref={panel}
      id={cardId}
      role="dialog"
      aria-modal="false"
      aria-label={label}
      data-side={position.top !== undefined ? "below" : "above"}
      style={{ position: "fixed", ...position }}
      className={children
        ? "mp-vote-preview z-30 block text-left text-xs font-normal text-[#142e29]"
        : "z-30 block overflow-y-auto rounded-xl border border-gray-200 bg-white p-3 text-left text-xs font-normal shadow-xl"}
    >
      {children ? (
        <div className="mp-vote-surface overflow-y-auto rounded-xl border border-[#c9dcd4] bg-white p-3 shadow-xl"
          style={{ maxHeight: position.maxHeight, transformOrigin: `${anchor.left - position.left}px ${position.top !== undefined ? "top" : "bottom"}` }}>
          {children}
        </div>
      ) : <CardBody key={id} id={id} />}
    </span>
  );
}

/**
 * An MP's name that shows their card: on hover and focus it previews, and a
 * click or tap keeps it open. The name itself links to the profile.
 */
export function MpName({ id, name }: { id: number; name: string }) {
  const { t } = useLang();
  const [open, setOpen] = useState<"hover" | "pinned" | null>(null);
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  const ref = useRef<HTMLSpanElement>(null);
  const cardId = useId();
  const show = (how: "hover" | "pinned") => {
    if (ref.current) setAnchor(anchorOf(ref.current));
    setOpen((now) => (now === "pinned" ? now : how));
  };
  const hide = () => setOpen((now) => (now === "pinned" ? now : null));
  return (
    <span
      ref={ref}
      onMouseEnter={() => show("hover")}
      onMouseLeave={hide}
      onBlur={(e) => {
        if (!ref.current?.contains(e.relatedTarget as Node | null)) hide();
      }}
    >
      <a
        href={`?mp=${id}`}
        className="text-blue-700 underline decoration-dotted underline-offset-2"
        onFocus={() => show("hover")}
      >
        {name}
      </a>
      <button
        type="button"
        aria-label={`${t.record.showCard}: ${name}`}
        aria-expanded={open !== null}
        aria-controls={cardId}
        onClick={() => (open === "pinned" ? setOpen(null) : show("pinned"))}
        className="ml-0.5 inline-flex h-4 w-4 items-center justify-center rounded-full border border-blue-700 align-super text-[10px] leading-none text-blue-700"
      >
        i
      </button>
      {open && anchor && <FloatingCard id={id} anchor={anchor} onClose={() => setOpen(null)} cardId={cardId} />}
    </span>
  );
}
