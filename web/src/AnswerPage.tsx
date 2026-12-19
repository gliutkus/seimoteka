import { useEffect, useState } from "react";
import { ApiError, getTurn } from "./api/client";
import { LanguageSwitch, useLang } from "./i18n";
import { stored, type Turn } from "./turn";
import { TurnView } from "./TurnView";

// One answer by its link (?t=…). Only that turn is shown, not the rest of its
// conversation, so sharing an answer does not share the other questions.
export default function AnswerPage({ id }: { id: string }) {
  const { t } = useLang();
  const [turn, setTurn] = useState<Turn | null>(null);
  const [problem, setProblem] = useState<"noSuchAnswer" | "failedToStart" | null>(null);

  useEffect(() => {
    getTurn(id).then(
      (found) => setTurn(stored(found)),
      (error) =>
        setProblem(error instanceof ApiError && (error.status === 404 || error.status === 422) ? "noSuchAnswer" : "failedToStart"),
    );
  }, [id]);

  return (
    <div className="chat-shell mx-auto max-w-3xl space-y-6 px-4 pb-8">
      <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2 pt-6">
        <h1 className="text-2xl font-semibold">
          <a className="flex items-center gap-2 tracking-tight" href="/"><span className="vote-mark" />{t.text.title}</a>
        </h1>
        <nav className="flex flex-wrap gap-x-4 text-sm">
          <a href="/" className="text-blue-700 underline">
            {t.text.askYourOwn}
          </a>
          <LanguageSwitch />
        </nav>
      </header>
      <p className="text-sm text-gray-500">{t.text.oneAnswer}</p>
      {problem && (
        <p role="alert" className="text-red-700">
          {t.text[problem]}
        </p>
      )}
      {turn && <TurnView turn={turn} linked={false} />}
    </div>
  );
}
