// "Restart server" in the header of the operator's interview pages: the local server
// starts again with the new code and .env (api/restart.py). The page stays as it is,
// so names typed and not yet saved are kept.
import { useEffect, useRef, useState } from "react";
import { changeReview, getReview } from "./api/client";
import "./publish.css";

const started = () => getReview<{ started: string }>("/server").then((s) => s.started);
const WAIT_SECONDS = 90;

export default function RestartButton() {
  const [before, setBefore] = useState<string | null>(null);
  const [state, setState] = useState<"idle" | "running" | "done">("idle");
  const [problem, setProblem] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    started().then(setBefore, () => {}); // not the computer with the recordings: no button
  }, []);
  if (!before) return null;

  const restart = async () => {
    setState("running");
    try {
      const old = await started();
      await changeReview("/server/restart");
      const end = Date.now() + WAIT_SECONDS * 1000;
      while ((await started().catch(() => old)) === old) {
        if (Date.now() > end) throw new Error("The server has not come back. Look at the terminal it runs in.");
        await new Promise((r) => setTimeout(r, 500));
      }
      setState("done");
    } catch (e) {
      setState("idle");
      setProblem(e instanceof Error ? e.message : "That did not work. Please try again.");
      dialog.current?.showModal();
    }
  };
  return (
    <span>
      <button type="button" disabled={state === "running"} onClick={() => void restart()}>
        {state === "running" ? "Restarting…" : state === "done" ? "Server restarted" : "Restart server"}
      </button>
      <dialog ref={dialog} className="publish" aria-labelledby="restart-title">
        <h2 id="restart-title">Restart server</h2>
        <p role="alert">{problem}</p>
        <div className="publish-actions">
          <button type="button" onClick={() => dialog.current?.close()}>
            Close
          </button>
        </div>
      </dialog>
    </span>
  );
}
