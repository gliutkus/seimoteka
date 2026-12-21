// A bar at the bottom of the operator's pages: what runs on this computer and the
// memory it takes (api/activity.py). Only the computer with the recordings has it.
import { useEffect, useState } from "react";
import { getReview, type MachineActivity as Activity } from "./api/client";
import "./activity.css";

const EVERY_MS = 4000;
const HEAVY = 4 * 2 ** 30; // a job holding more than this is shown as a warning
const gb = (bytes: number) => `${(bytes / 2 ** 30).toFixed(1)} GB`;
const time = (s: number) =>
  s < 3600 ? `${Math.max(1, Math.round(s / 60))} min` : `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min`;

export default function ActivityBar() {
  const [now, setNow] = useState<Activity | null>(null);
  const [gone, setGone] = useState(false);
  const [open, setOpen] = useState(false);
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
  const heavy = work.some((j) => j.memory > HEAVY);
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
                  </td>
                  <td>{gb(j.memory)}</td>
                  <td>{Math.round(j.cpu)}%</td>
                  <td>{time(j.seconds)}</td>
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
        <span className={`activity-jobs${heavy ? " heavy" : ""}`} role="status">
          {work.length ? work.map((j) => `${j.name} · ${gb(j.memory)}`).join("  |  ") : "Nothing is running."}
        </span>
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Hide" : "Details"}
        </button>
      </div>
    </aside>
  );
}
