import { useEffect, useState } from "react";
import { ApiError, getTurn } from "./api/client";
import SiteHeader from "./SiteHeader";
import { useLang } from "./i18n";
import { stored, type Turn } from "./turn";
import { TurnView } from "./TurnView";

// One answer by its link (?t=…). Only that turn is shown, not the rest of its
// conversation, so sharing an answer does not share the other questions.
export default function AnswerPage({ id }: { id: string }) {
  const { t } = useLang();
  const [turn, setTurn] = useState<Turn | null>(null);
  const [problem, setProblem] = useState<"noSuchAnswer" | "failedToStart" | null>(null);

  useEffect(() => {
    let cancelled = false;
    setTurn(null);
    setProblem(null);
    getTurn(id).then(
      (found) => {
        if (!cancelled) setTurn(stored(found));
      },
      (error) => {
        if (!cancelled) {
          setProblem(
            error instanceof ApiError && (error.status === 404 || error.status === 422)
              ? "noSuchAnswer"
              : "failedToStart",
          );
        }
      },
    );
    return () => {
      cancelled = true;
    };
  }, [id]);

  return (
    <div className="chat-shell mx-auto max-w-3xl space-y-6 px-4 pb-8">
      <SiteHeader heading>
        <a href="?chat=1">
          {t.text.askYourOwn}
        </a>
      </SiteHeader>
      <main className="space-y-6">
        <p className="text-sm text-gray-500">{t.text.oneAnswer}</p>
        {problem && (
          <p role="alert" className="text-red-700">
            {t.text[problem]}
          </p>
        )}
        {turn && <TurnView turn={turn} linked={false} />}
      </main>
    </div>
  );
}
