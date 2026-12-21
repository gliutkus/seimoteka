// Whether an answer was useful: yes or no, and for a no, what was wrong. Kept with
// the answer (api/stats.py), without who said it.
import { useState } from "react";
import { rateAnswer, type Reason } from "./api/client";
import { useLang } from "./i18n";

const REASONS: Reason[] = ["wrong", "incomplete", "off_topic", "unclear"];

export default function Rate({ turn }: { turn: string }) {
  const { t } = useLang();
  const [said, setSaid] = useState<"yes" | "no" | "why" | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  async function rate(next: "yes" | "no" | "why", reason?: Reason) {
    setBusy(true);
    setFailed(false);
    try {
      await rateAnswer(turn, next === "yes", reason);
      setSaid(next);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="answer-rating">
      {said === null ? (
        <>
          <span>{t.text.wasUseful}</span>
          <button type="button" disabled={busy} onClick={() => void rate("yes")}>
            {t.text.useful}
          </button>
          <button type="button" disabled={busy} onClick={() => void rate("no")}>
            {t.text.notUseful}
          </button>
        </>
      ) : (
        <span role="status">{t.text.ratingThanks}</span>
      )}
      {said === "no" && (
        <>
          <span>{t.text.whatWasWrong}</span>
          {REASONS.map((reason) => (
            <button key={reason} type="button" disabled={busy} onClick={() => void rate("why", reason)}>
              {t.reasons[reason]}
            </button>
          ))}
        </>
      )}
      {failed && <span role="alert">{t.text.ratingFailed}</span>}
    </div>
  );
}
