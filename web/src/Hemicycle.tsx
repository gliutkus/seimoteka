// A vote as a hemicycle: one dot per listed MP, coloured by their choice,
// grouped by fraction from left to right, largest fraction first. The record
// has no seating plan, so the dots are not the MPs' real seats; the page says so.
// Hovering a dot shows the MP's card; a click or tap keeps it open. The same
// MPs are in the table below, which is how a keyboard or screen reader gets
// to each of them.
import { useEffect, useMemo, useRef, useState } from "react";
import type { MemberChoice, VoteView } from "./api/client";
import { election2024 } from "./election2024";
import { PartyLink } from "./PartyPage";
import { MpPortrait } from "./MpPortrait";
import { useLang } from "./i18n";
import { type Anchor, anchorOf, CHOICE_COLORS, FloatingCard } from "./mp";

const ROWS = 8;
const INNER = 0.38; // the innermost row's radius, as a share of the outer one

interface Seat {
  x: number;
  y: number;
  angle: number;
}

/** Seats on ROWS arcs, each row holding seats in proportion to its length,
 * ordered by angle from the left so that a group of seats forms a wedge. */
export function seats(n: number): Seat[] {
  const radii = Array.from({ length: ROWS }, (_, i) => INNER + ((1 - INNER) * i) / (ROWS - 1));
  const total = radii.reduce((a, b) => a + b, 0);
  const perRow = radii.map((r) => Math.floor((n * r) / total));
  for (let left = n - perRow.reduce((a, b) => a + b, 0), i = ROWS - 1; left > 0; left--, i = (i + ROWS - 1) % ROWS) {
    perRow[i] += 1;
  }
  const all: Seat[] = [];
  radii.forEach((r, row) => {
    const k = perRow[row];
    for (let j = 0; j < k; j++) {
      const angle = k === 1 ? Math.PI / 2 : Math.PI - (Math.PI * j) / (k - 1);
      all.push({ x: r * Math.cos(angle), y: r * Math.sin(angle), angle });
    }
  });
  return all.sort((a, b) => b.angle - a.angle || a.y - b.y);
}

const CHOICE_ORDER = ["uz", "a", "susilaike", "b", "pries", "nebalsavo"];

export function Hemicycle({ vote }: { vote: VoteView }) {
  const { t } = useLang();
  const [active, setActive] = useState<{ member: MemberChoice; anchor: Anchor; pinned: boolean } | null>(null);
  const figure = useRef<HTMLElement>(null);
  const dismiss = useRef<number | undefined>(undefined);
  const cancelDismiss = () => window.clearTimeout(dismiss.current);
  const leave = () => {
    cancelDismiss();
    dismiss.current = window.setTimeout(() => setActive((now) => (now?.pinned ? now : null)), 80);
  };
  useEffect(() => {
    const outside = (e: PointerEvent) => {
      if (!(
        e.target instanceof Element &&
        figure.current?.contains(e.target) &&
        e.target.closest("[data-mp], [role=dialog]")
      ))
        setActive(null);
    };
    // A wheel gesture can start at the page boundary without firing scroll.
    // Let a clipped card scroll internally until it reaches its own edge.
    const wheel = (event: WheelEvent) => {
      if (event.ctrlKey) return;
      const surface = event.target instanceof Element && event.target.closest(".mp-vote-surface");
      if (surface && figure.current?.contains(surface)) {
        const remaining = surface.scrollHeight - surface.clientHeight - surface.scrollTop;
        if (event.deltaY > 0 ? remaining > 1 : event.deltaY < 0 && surface.scrollTop > 0) return;
      }
      cancelDismiss();
      setActive(null);
    };
    window.addEventListener("wheel", wheel, { passive: true, capture: true });
    document.addEventListener("pointerdown", outside);
    return () => {
      cancelDismiss();
      window.removeEventListener("wheel", wheel, true);
      document.removeEventListener("pointerdown", outside);
    };
  }, []);

  // Fractions in the vote's order (largest first); within one, by choice, so
  // a fraction's choices read as bands.
  const ordered = useMemo(() => {
    const rank = new Map(vote.fractions.map((f, i) => [f.fraction ?? "", i]));
    return [...vote.members].sort(
      (a, b) =>
        (rank.get(a.fraction ?? "") ?? 99) - (rank.get(b.fraction ?? "") ?? 99) ||
        CHOICE_ORDER.indexOf(a.choice) - CHOICE_ORDER.indexOf(b.choice) ||
        a.name.localeCompare(b.name, "lt"),
    );
  }, [vote]);
  const places = useMemo(() => seats(ordered.length), [ordered.length]);
  const dot = (0.5 * (1 - INNER)) / (ROWS - 1);
  // Each fraction's name over the middle of its wedge.
  const labels = useMemo(() => {
    const spans = new Map<string, number[]>();
    ordered.forEach((m, i) => {
      const name = m.fraction ?? t.record.noFraction;
      spans.set(name, [...(spans.get(name) ?? []), places[i].angle]);
    });
    // Several small factions can share the same angle at the end of a row.
    // Spread their labels along the arc while keeping them within the viewBox.
    const gap = Math.min(0.16, Math.PI / Math.max(1, spans.size - 1));
    let previous = Math.PI + gap;
    return [...spans].map(([name, angles], i) => {
      const centre = (Math.min(...angles) + Math.max(...angles)) / 2;
      const angle = Math.max((spans.size - i - 1) * gap, Math.min(centre, previous - gap));
      previous = angle;
      return { name, angle, radius: 1.12 };
    });
  }, [ordered, places, t]);

  // Hover previews unless a card is pinned; a click pins, and a second click on
  // the same dot closes it.
  const open = (member: MemberChoice, target: Element, pinned: boolean) => {
    cancelDismiss();
    setActive((now) => {
      if (pinned && now?.pinned && now.member.mp_id === member.mp_id) return null;
      if (now?.pinned && !pinned) return now;
      const anchor = anchorOf(target);
      return { member, anchor, pinned };
    });
  };
  const close = () => setActive(null);
  const member = active?.member;
  const filing = member && election2024[member.mp_id];
  const [cursor, setCursor] = useState(0);
  const activeCursor = ordered.length ? Math.min(cursor, ordered.length - 1) : 0;
  const summary = vote.fractions.map((f) => `${f.fraction ?? t.record.noFraction}: ${f.listed}`).join(", ");

  return (
    <figure
      ref={figure}
      className="flex min-w-0 flex-col justify-between gap-4 rounded-3xl border border-[#dbe4dc] bg-white p-4 sm:p-6 text-[#142e29]"
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) leave();
      }}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-1">
        <h2 className="font-semibold">{t.record.hemicycle}</h2>
        <span className="text-xs text-[#45645c]">{t.record.dotHint}</span>
      </div>
      <svg
        viewBox="-1.7 -1.22 3.4 1.28"
        className="mx-auto block w-full"
        role="group"
        aria-label={`${t.record.hemicycle}. ${summary}`}
      >
        {ordered.map((member, i) => {
          const seat = places[i];
          return (
            <circle
              key={member.mp_id}
              cx={seat.x}
              cy={-seat.y}
              r={dot}
              fill={CHOICE_COLORS[member.choice] ?? "#9ca3af"}
              stroke={active?.member.mp_id === member.mp_id ? "#142e29" : "none"}
              strokeWidth={dot / 3}
              className="cursor-pointer"
              data-mp={member.mp_id}
              role="button"
              tabIndex={i === activeCursor ? 0 : -1}
              aria-label={member.name + " · " + (t.choices[member.choice] ?? member.choice)}
              aria-expanded={active?.member.mp_id === member.mp_id}
              // Scrolling can move dots under a stationary pointer. Only a
              // deliberate pointer move should reopen a dismissed preview.
              onPointerMove={(e) => {
                if (e.pointerType !== "mouse" || active?.pinned) return;
                if (active?.member.mp_id === member.mp_id) cancelDismiss();
                else open(member, e.currentTarget, false);
              }}
              onPointerLeave={leave}
              onFocus={(e) => {
                if (e.currentTarget.matches(":focus-visible")) {
                  setActive(null);
                  open(member, e.currentTarget, false);
                }
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  open(member, e.currentTarget, true);
                  return;
                }
                if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;
                e.preventDefault();
                const delta = e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 1;
                const next = (i + delta + ordered.length) % ordered.length;
                setCursor(next);
                figure.current?.querySelectorAll<SVGCircleElement>("[data-mp]")[next]?.focus();
              }}
              onClick={(e) => open(member, e.currentTarget, true)}
            />
          );
        })}
        {labels.map((label) => (
          <text
            key={label.name}
            x={(label.radius + 0.02) * Math.cos(label.angle)}
            y={-label.radius * Math.sin(label.angle)}
            textAnchor={label.angle > 1.75 ? "end" : label.angle < 1.39 ? "start" : "middle"}
            fontSize="0.055"
            fill="#4b5563"
          >
            {label.name}
          </text>
        ))}
      </svg>
      <figcaption className="flex flex-wrap justify-center gap-x-4 gap-y-1 text-sm text-[#45645c]">
        {CHOICE_ORDER.filter((c) => vote.members.some((m) => m.choice === c)).map((c) => (
          <span key={c} className="inline-flex items-center gap-1">
            <span className="h-3 w-3 rounded-full" style={{ background: CHOICE_COLORS[c] }} />
            {t.choices[c] ?? c} ({vote.members.filter((m) => m.choice === c).length})
          </span>
        ))}
      </figcaption>
      {active && member && (
        <FloatingCard
          id={member.mp_id}
          label={member.name}
          anchor={active.anchor}
          onClose={close}
          events={{ onPointerEnter: cancelDismiss, onPointerLeave: leave, onFocus: cancelDismiss }}
        >
          <div key={member.mp_id} className="mp-vote-details space-y-3">
            <div className="flex items-center gap-3">
              <MpPortrait key={member.mp_id} id={member.mp_id} name={member.name} url={member.portrait_url} />
              <div className="min-w-0 flex-1">
                <strong className="block text-base leading-tight">{member.name}</strong>
                {member.party_at_vote ? (
                  <p className="mt-1 text-[#45645c]">
                    {t.record.partyAtVote} · <PartyLink name={member.party_at_vote} basis="membership" vote={vote.id} />
                  </p>
                ) : filing?.party ? (
                  <p className="mt-1 text-[#45645c]">
                    <a
                      className="underline underline-offset-2"
                      target="_blank"
                      rel="noopener noreferrer"
                      href={`https://www.vrk.lt/statiniai/puslapiai/rinkimai/1544/rnk1870/kandidatai/KandidatasAnketa_rkndId-${filing.candidate}.html`}
                    >
                      {t.record.declaredParty}
                    </a>{" "}
                    · <PartyLink name={filing.party} basis="declared" vote={vote.id} />
                  </p>
                ) : (
                  member.nominated_by && (
                    <p className="mt-1 text-[#45645c]">
                      {member.nominated_by.startsWith("Išsikėlė") ? (
                        t.record.selfNominated
                      ) : (
                        <>
                          {t.record.nominatedBy} ·{" "}
                          <PartyLink name={member.nominated_by} basis="nomination" vote={vote.id} />
                        </>
                      )}
                    </p>
                  )
                )}
              </div>
              <button
                type="button"
                className="self-start px-2 text-lg"
                aria-label={t.record.closePreview}
                onClick={close}
              >
                ×
              </button>
            </div>
            <div className="flex items-center justify-between gap-2">
              <span>{t.record.groupAtVote}</span>
              <strong className="rounded-md bg-[#eff5f1] px-2 py-1">{member.fraction ?? t.record.groupMissing}</strong>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#dbe4dc] pt-3">
              <span className="flex items-center gap-2 font-semibold">
                <span className="size-2.5 rounded-full" style={{ background: CHOICE_COLORS[member.choice] }} />
                {t.choices[member.choice] ?? member.choice}
              </span>
              <a className="rounded-lg bg-[#00765c] px-3 py-2 font-semibold text-white" href={`?mp=${member.mp_id}`}>
                {t.record.profile} →
              </a>
            </div>
          </div>
        </FloatingCard>
      )}
    </figure>
  );
}
