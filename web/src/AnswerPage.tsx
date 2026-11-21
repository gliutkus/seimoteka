import { useEffect, useState } from "react";
import { ApiError, getTurn } from "./api/client";
import { TEXT } from "./labels";
import { stored, type Turn } from "./turn";
import { TurnView } from "./TurnView";

// One answer by its link (?t=…). Only that turn is shown, not the rest of its
// conversation, so sharing an answer does not share the other questions.
export default function AnswerPage({ id }: { id: string }) {
  const [turn, setTurn] = useState<Turn | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    getTurn(id).then(
      (found) => setTurn(stored(found)),
      (error) =>
        setProblem(error instanceof ApiError && (error.status === 404 || error.status === 422) ? TEXT.noSuchAnswer : TEXT.failedToStart),
    );
  }, [id]);

  return (
    <div className="mx-auto max-w-3xl space-y-6 px-4 pb-8">
      <header className="flex items-baseline justify-between gap-4 pt-6">
        <h1 className="text-2xl font-semibold">
          <a href="/">{TEXT.title}</a>
        </h1>
        <a href="/" className="text-sm text-blue-700 underline">
          {TEXT.askYourOwn}
        </a>
      </header>
      <p className="text-sm text-gray-500">{TEXT.oneAnswer}</p>
      {problem && (
        <p role="alert" className="text-red-700">
          {problem}
        </p>
      )}
      {turn && <TurnView turn={turn} linked={false} />}
    </div>
  );
}
