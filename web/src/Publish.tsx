// "Publish" in the header of the operator's interview pages: sends the local record
// to the public server (api/publish.py), after showing what would be sent.
import { useRef } from "react";
import { changeReview, type Publish } from "./api/client";
import { useChange, useLive } from "./Review";
import "./publish.css";

const when = (iso: string) => new Date(iso).toLocaleString("lt-LT", { dateStyle: "short", timeStyle: "short" });

export default function PublishButton() {
  const { value: last, reload } = useLive<Publish>("/publish", (p) => p.state === "running");
  const { busy, problem, run } = useChange(reload);
  const dialog = useRef<HTMLDialogElement>(null);
  if (!last) return null; // a computer without the recordings has nothing to publish
  const running = last.state === "running";
  return (
    <span>
      <button
        type="button"
        onClick={() => {
          void reload();
          dialog.current?.showModal();
        }}
      >
        {running ? "Publishing…" : last.state === "failed" ? "Publish (failed)" : last.new ? `Publish (${last.new} new)` : "Publish"}
      </button>
      <dialog ref={dialog} className="publish" aria-labelledby="publish-title">
        <h2 id="publish-title">Publish to the website</h2>
        <p>
          {last.published_at ? `Last published ${when(last.published_at)}. ` : "Nothing has been published from this page yet. "}
          {last.new} {last.new === 1 ? "interview" : "interviews"} added since.
        </p>
        {last.unchecked > 0 && (
          <p>
            <strong>{last.unchecked}</strong> {last.unchecked === 1 ? "interview was" : "interviews were"} named by voice
            and not checked by ear. <a href="?p=bulk">Check them</a>
          </p>
        )}
        <p className="note">
          Everything in this computer's database is sent: votes, documents and interviews. Accounts, conversations and
          voice profiles are not.
        </p>
        {last.problem && <p role="alert">{last.problem}</p>}
        {!last.target && !last.problem && (
          <p>
            To turn this on, add <code>PUBLISH_TARGET=user@server:folder</code> to <code>.env</code> and restart the
            server.
          </p>
        )}
        {running && (
          <div role="status">
            <progress aria-label="Publishing" />
            <p className="note">{last.lines.at(-1) ?? "Reading the database"}</p>
            <p className="note">This takes a few minutes. You can close the page.</p>
          </div>
        )}
        {problem && <p role="alert">{problem}</p>}
        {last.state === "done" && <p role="status">Published. The website has the new data.</p>}
        {last.state === "failed" && (
          <div role="alert">
            The last publish failed.
            <pre>{last.lines.join("\n")}</pre>
          </div>
        )}
        <div className="publish-actions">
          <button type="button" onClick={() => dialog.current?.close()}>
            Close
          </button>
          <button type="button" className="primary" disabled={busy || running || !last.target} onClick={() => void run(() => changeReview("/publish"))}>
            {running ? "Publishing…" : last.target ? `Publish to ${last.target.split(":")[0].split("@").at(-1)}` : "Publish"}
          </button>
        </div>
      </dialog>
    </span>
  );
}
