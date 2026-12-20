// Lines to read while something long runs: what MPs said in the chamber and what
// old Lithuanian texts say, one at a time, each with a link to its source. They
// stand word for word as in the source ("…" marks a cut), and every parliamentary
// group has the same number of them.
import { useState } from "react";
import lines from "./loadingLines.json";
import "./loadingLines.css";

type Props = { dismissLabel?: string };

export default function LoadingLines({ dismissLabel }: Props) {
  const [line] = useState(() => lines[Math.floor(Math.random() * lines.length)]);
  const [dismissed, setDismissed] = useState(false);
  if (dismissed) return null;

  return (
    <figure className={dismissLabel ? "loading-lines loading-popup" : "loading-lines"}>
      {dismissLabel && (
        <button type="button" aria-label={dismissLabel} onClick={() => setDismissed(true)}>×</button>
      )}
      <div lang="lt">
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
