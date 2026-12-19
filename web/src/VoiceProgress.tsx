import { useEffect, useState } from "react";
import { getReview, type VoiceCoverage } from "./api/client";

const duration = (s: number) => `${Math.floor(s / 60).toLocaleString("en-GB")} min ${s % 60} s`;
const fold = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

export default function VoiceProgress() {
  const [data, setData] = useState<VoiceCoverage | null>();
  const [failed, setFailed] = useState(false);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("");
  const [sort, setSort] = useState("least");
  const [revision, refresh] = useState(0);
  useEffect(() => {
    let current = true;
    getReview<VoiceCoverage | null>("/voice-coverage").then(
      (result) => current && setData(result),
      () => current && setFailed(true),
    );
    return () => { current = false; };
  }, [revision]);

  const members = data?.members ?? [];
  const ready = members.filter((m) => m.ready).length;
  const rows = members.filter((m) => fold(m.name).includes(fold(query.trim())) &&
    (!filter || (filter === "missing" && !m.ready) ||
      (filter === "thin" && m.sittings < data!.target_sittings) ||
      (filter === "unheard" && !m.interviews))).sort((a, b) => {
    const diff = sort === "least" ? Number(a.ready) - Number(b.ready) || a.sitting_seconds - b.sitting_seconds
      : sort === "most" ? b.sitting_seconds - a.sitting_seconds
      : sort === "interviews" ? b.interview_seconds - a.interview_seconds : 0;
    return diff || a.name.localeCompare(b.name, "lt");
  });

  return (
    <section className="voice-progress">
      <div className="voice-heading">
        <h2>Voice fingerprints · All time</h2>
        <button className="admin-link" onClick={() => { setFailed(false); setData(undefined); refresh(revision + 1); }}>Refresh</button>
      </div>
      {failed ? <p role="alert">Could not load voice coverage. Try refreshing.</p>
        : data === undefined ? <p>Loading voice coverage…</p>
        : data === null ? <p>Voice profiles are stored locally. Open this page on the machine that processes recordings.</p>
        : <>
          <div className="voice-metrics">
            <div><strong>{ready} / {members.length}</strong> MPs with fingerprints
              <progress aria-label="MPs with fingerprints" value={ready} max={members.length || 1} />
              {members.length - ready} missing · {members.filter((m) => !m.ready && m.mandate_ended).length} with ended mandates
            </div>
            <div><strong>{duration(members.reduce((n, m) => n + m.sitting_seconds, 0))}</strong> Seimas samples
              <span>{duration(members.reduce((n, m) => n + m.interview_seconds, 0))} of reviewed MP interviews</span>
            </div>
            <div><strong>{data.run} / {data.bar}</strong> blind tests without a wrong name
              <progress aria-label="Blind tests without a wrong name" value={Math.min(data.run, data.bar)} max={data.bar} />
              {Math.max(0, data.bar - data.run)} more to reach the validation target
            </div>
          </div>
          <p>Blind tests · {data.right} correct names · {data.wrong} wrong · {data.miss} missed MPs · {data.quiet} correctly left unnamed.
            A wrong name resets the streak. A reviewer still confirms speakers.</p>
          <details>
            <summary>Minutes and next steps by MP</summary>
            <p>Fingerprints use labelled sitting audio. Each model needs a sample. The collection goal is {data.target_sittings} sittings per MP.
              Reviewed interview minutes are counted separately and do not build MP fingerprints.</p>
            <div className="voice-controls">
              <input aria-label="Search MPs" placeholder="Search MPs" type="search" value={query} onChange={(e) => setQuery(e.target.value)} />
              <select aria-label="Voice coverage" value={filter} onChange={(e) => setFilter(e.target.value)}>
                <option value="">All MPs</option>
                <option value="missing">Missing fingerprint</option>
                <option value="thin">Below sitting goal</option>
                <option value="unheard">No reviewed interview</option>
              </select>
              <select aria-label="Sort voice coverage" value={sort} onChange={(e) => setSort(e.target.value)}>
                <option value="least">Missing first, then least audio</option>
                <option value="most">Most sitting audio</option>
                <option value="interviews">Most interview audio</option>
                <option value="name">Name</option>
              </select>
              <span role="status">{rows.length} of {members.length}</span>
            </div>
            <div className="admin-table">
              <table aria-label="MP voice coverage">
                <thead><tr><th>MP</th><th>Sitting audio</th><th>Sittings</th><th>Interview audio</th><th>Episodes</th><th>Fingerprint</th></tr></thead>
                <tbody>{rows.map((m) => (
                  <tr key={m.mp_id}>
                    <td>{m.name}{m.mandate_ended && <small>Mandate ended</small>}</td>
                    <td>{duration(m.sitting_seconds)}</td>
                    <td>{m.sittings}</td>
                    <td>{duration(m.interview_seconds)}</td>
                    <td>{m.interviews}</td>
                    <td>{m.ready ? "Ready" : m.sittings ? "Missing model sample" : "Needs a sitting sample"}
                      {m.ready && m.sittings < data.target_sittings && <small>{data.target_sittings - m.sittings} more sittings to goal</small>}
                    </td>
                  </tr>
                ))}</tbody>
              </table>
              {!rows.length && <p>No MPs match these filters.</p>}
            </div>
          </details>
        </>}
    </section>
  );
}
