// A vote as a hemicycle: one dot per listed MP, coloured by their choice,
// grouped by fraction from left to right, largest fraction first. The record
// has no seating plan, so the dots are not the MPs' real seats; the page says so.
// Hovering a dot shows the MP's card; a click or tap keeps it open. The same
// MPs are in the table below, which is how a keyboard or screen reader gets
// to each of them.
import { useMemo, useState } from "react";
import type { MemberChoice, VoteView } from "./api/client";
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
  const [active, setActive] = useState<{ id: number; anchor: Anchor; pinned: boolean } | null>(null);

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
    // Labels of neighbouring small wedges would overlap: each one within
    // 0.25 rad of the previous steps outwards.
    let previous = { angle: Infinity, radius: 1.1 };
    return [...spans].map(([name, angles]) => {
      const angle = (Math.min(...angles) + Math.max(...angles)) / 2;
      const radius = previous.angle - angle < 0.25 ? previous.radius + 0.1 : 1.1;
      previous = { angle, radius };
      return { name, angle, radius };
    });
  }, [ordered, places, t]);

  // Hover previews unless a card is pinned; a click pins, and a second click on
  // the same dot closes it.
  const open = (member: MemberChoice, target: Element, pinned: boolean) =>
    setActive((now) => {
      if (pinned && now?.pinned && now.id === member.mp_id) return null;
      if (now?.pinned && !pinned) return now;
      return { id: member.mp_id, anchor: anchorOf(target), pinned };
    });
  const close = () => setActive(null);
  const summary = vote.fractions
    .map((f) => `${f.fraction ?? t.record.noFraction}: ${f.listed}`)
    .join(", ");

  return (
    <figure className="space-y-2">
      <svg
        viewBox="-1.7 -1.22 3.4 1.28"
        className="mx-auto block w-full"
        role="img"
        aria-label={`${t.record.hemicycle}. ${summary}`}
        onMouseLeave={() => setActive((now) => (now?.pinned ? now : null))}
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
              stroke={active?.id === member.mp_id ? "#111827" : "none"}
              strokeWidth={dot / 3}
              className="cursor-pointer"
              data-mp={member.mp_id}
              onMouseEnter={(e) => open(member, e.currentTarget, false)}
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
      <figcaption className="flex flex-wrap justify-center gap-x-4 gap-y-1 text-xs text-gray-600">
        {CHOICE_ORDER.filter((c) => vote.members.some((m) => m.choice === c)).map((c) => (
          <span key={c} className="inline-flex items-center gap-1">
            <span className="h-3 w-3 rounded-full" style={{ background: CHOICE_COLORS[c] }} />
            {t.choices[c] ?? c} ({vote.members.filter((m) => m.choice === c).length})
          </span>
        ))}
      </figcaption>
      {active && <FloatingCard id={active.id} anchor={active.anchor} onClose={close} />}
    </figure>
  );
}
