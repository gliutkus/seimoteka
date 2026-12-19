// Lines to read while something long runs: what MPs said in the chamber and what
// old Lithuanian texts say, one at a time, each with a link to its source. They
// stand word for word as in the source ("…" marks a cut), and every parliamentary
// group has the same number of them. A line stays while the pointer or the focus
// is on it.
import { useEffect, useState } from "react";
import lines from "./loadingLines.json";

const SECONDS = 5;

function shuffled() {
  const order = lines.map((_, i) => i);
  for (let i = order.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [order[i], order[j]] = [order[j], order[i]];
  }
  return order;
}

export default function LoadingLines() {
  const [order] = useState(shuffled);
  const [at, setAt] = useState(0);
  const [held, setHeld] = useState(false);
  useEffect(() => {
    if (held) return;
    const timer = setInterval(() => setAt((n) => (n + 1) % order.length), SECONDS * 1000);
    return () => clearInterval(timer);
  }, [held, order]);
  const line = lines[order[at]];
  return (
    <figure
      className="loading-lines"
      lang="lt"
      onMouseEnter={() => setHeld(true)}
      onMouseLeave={() => setHeld(false)}
      onFocus={() => setHeld(true)}
      onBlur={() => setHeld(false)}
    >
      <div key={at}>
        <blockquote>„{line.text}“</blockquote>
        <figcaption>
          {line.who} ·{" "}
          <a href={line.url} target="_blank" rel="noreferrer">
            {line.from} ↗
          </a>
        </figcaption>
      </div>
    </figure>
  );
}
