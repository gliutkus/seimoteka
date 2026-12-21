// A bar at the bottom of the operator's pages: what runs on this computer and the
// memory it takes (api/activity.py). Only the computer with the recordings has it.
import { useEffect, useState } from "react";
import { ApiError, changeReview, getReview, type MachineActivity as Activity } from "./api/client";
import { confirmed } from "./confirm";
import "./activity.css";

const EVERY_MS = 4000;
const RUN = 30; // videos in a run started from the bar
// The bulk page follows a run only while it knows of one.
export const BULK_CHANGED = "seimoteka-bulk";
const HEAVY = 4 * 2 ** 30; // a job holding more than this is shown as a warning
const gb = (bytes: number) => `${(bytes / 2 ** 30).toFixed(1)} GB`;
const time = (s: number) =>
  s < 3600 ? `${Math.max(1, Math.round(s / 60))} min` : `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min`;

type Job = Activity["jobs"][number];
const step = (j: Job) =>
  [j.doing + (j.percent !== null ? ` ${j.percent}%` : ""), !j.waiting && j.step_seconds > 0 && time(j.step_seconds)]
    .filter(Boolean)
    .join(" · ");

export default function ActivityBar() {
  const [now, setNow] = useState<Activity | null>(null);
  const [gone, setGone] = useState(false);
  const [open, setOpen] = useState(false);
  const [stopping, setStopping] = useState<string[]>([]);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (gone) return;
    let stop = false;
    const look = () => {
      if (document.hidden) return;
      getReview<Activity>("/activity").then(
        (found) => !stop && setNow(found),
        () => !stop && setGone(true), // not this computer: no bar
      );
    };
    look();
    const timer = setInterval(look, EVERY_MS);
    return () => {
      stop = true;
      clearInterval(timer);
    };
  }, [gone]);
  if (!now || gone) return null;

  const used = now.total - now.available;
  const work = now.jobs.filter((j) => j.name !== "This server");
  const active = work.filter((j) => !j.waiting);
  const waiting = work.length - active.length;

  const skip = async (j: Job) => {
    const id = j.video_id;
    if (!id) return;
    const sure = await confirmed(
      `Skip “${j.title}”? Its work so far is lost, and the next video starts. You can try it again later from the Failed list.`,
      "Skip this video",
    );
    if (!sure) return;
    setProblem("");
    setStopping((ids) => [...ids, id]);
    try {
      await changeReview(`/${encodeURIComponent(id)}/stop`);
      setNow(await getReview<Activity>("/activity"));
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : "That did not work. Please try again.");
    } finally {
      setStopping((ids) => ids.filter((other) => other !== id));
    }
  };
  const bulkRun = async (start: boolean) => {
    const sure =
      start ||
      (await confirmed(
        "Stop the bulk run now? The video it is on is cut short, and the next run takes it again.",
        "Stop the run",
      ));
    if (!sure) return;
    setProblem("");
    setBusy(true);
    try {
      await (start ? changeReview("/bulk", { count: RUN }) : changeReview("/bulk?now=true", {}, "DELETE"));
      window.dispatchEvent(new Event(BULK_CHANGED));
      setNow(await getReview<Activity>("/activity"));
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : "That did not work. Please try again.");
    } finally {
      setBusy(false);
    }
  };
  const skipButton = (j: Job) =>
    j.can_stop && (
      <button type="button" disabled={stopping.includes(j.video_id ?? "")} onClick={() => void skip(j)}>
        {stopping.includes(j.video_id ?? "") ? "Skipping…" : "Skip"}
      </button>
    );
  return (
    <aside className={`activity${open ? " open" : ""}`} aria-label="Activity on this computer">
      {open && (
        <div className="activity-details">
          <h2>Jobs started by Seimoteka</h2>
          <table>
            <thead>
              <tr>
                <th scope="col">What</th>
                <th scope="col">Memory</th>
                <th scope="col">CPU</th>
                <th scope="col">Running for</th>
              </tr>
            </thead>
            <tbody>
              {now.jobs.map((j) => (
                <tr key={j.pid} className={j.memory > HEAVY ? "heavy" : undefined}>
                  <td>
                    {j.video_id ? (
                      <a href={`?p=review&video=${encodeURIComponent(j.video_id)}`} lang="lt">
                        {j.name}
                      </a>
                    ) : (
                      j.name
                    )}
                    {j.helpers.length > 0 && <small> with {j.helpers.join(", ")}</small>}
                    {j.doing && <small className="activity-step">{step(j)}</small>}
                    {j.warning && <strong className="activity-warning">⚠ {j.warning}</strong>}
                  </td>
                  <td>{gb(j.memory)}</td>
                  <td>{Math.round(j.cpu)}%</td>
                  <td>
                    {time(j.seconds)} {skipButton(j)}
                  </td>
                </tr>
              ))}
              {now.containers.map((c) => (
                <tr key={c.name}>
                  <td>{c.name}</td>
                  <td>{gb(c.memory)}</td>
                  <td>{Math.round(c.cpu)}%</td>
                  <td />
                </tr>
              ))}
            </tbody>
          </table>
          <h2>Largest other programs</h2>
          <ul>
            {now.others.map((o) => (
              <li key={o.name}>
                {o.name} <span>{gb(o.memory)}</span>
              </li>
            ))}
          </ul>
          <p className="note">
            Memory as macOS counts it, with what it has compressed or put on disk. Docker's own machine, which runs the
            database, shows among the other programs.
          </p>
        </div>
      )}
      <div className="activity-bar">
        <span className="activity-memory">
          <meter min={0} max={now.total} high={now.total * 0.85} value={used} aria-label="Memory in use" />
          Memory {gb(used)} of {gb(now.total)}
          {now.swap > 2 ** 30 && <> · on disk {gb(now.swap)}</>}
        </span>
        <div className="activity-jobs">
          {!work.length && "Nothing is running."}
          {active.map((j) => (
            <div key={j.pid} className="activity-job">
              <span>
                {j.warning && (
                  <strong className="activity-warning" role="status">
                    ⚠ {j.warning}
                  </strong>
                )}
                <strong>{j.doing ? step(j) : j.name}</strong>
                {j.title && <span lang="lt">{j.title}</span>}
                <span className={j.memory > HEAVY ? "heavy" : undefined}>{gb(j.memory)}</span>
              </span>
              {skipButton(j)}
            </div>
          ))}
          {waiting > 0 && (
            <small>
              {waiting} more {waiting === 1 ? "video waits" : "videos wait"} for {waiting === 1 ? "its" : "their"} turn
            </small>
          )}
          {problem && <span role="alert">{problem}</span>}
        </div>
        {now.bulk.running && (
          <span>
            Bulk run: {now.bulk.done} of {now.bulk.count}
          </span>
        )}
        <button type="button" disabled={busy} onClick={() => void bulkRun(!now.bulk.running)}>
          {now.bulk.running ? (busy ? "Stopping…" : "Stop bulk run") : busy ? "Starting…" : `Start bulk run (${RUN})`}
        </button>
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Hide" : "Details"}
        </button>
      </div>
    </aside>
  );
}
