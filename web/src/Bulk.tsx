// Automatic voice naming in bulk (?p=bulk), for the operator: start a run over the
// waiting videos, watch it, and check the names it gave by ear, each in an
// embedded player that opens at the named person's longest passage.
import { useEffect, useRef, useState } from "react";
import { useAccount } from "./account";
import { type AutoVideo, type Bulk, changeReview } from "./api/client";
import { clock } from "./Interviews";
import { Out, STATES, useChange, useLive, videoUrl } from "./Review";
import { confirmed } from "./confirm";
import PublishButton from "./Publish";
import RestartButton from "./Restart";
import ActivityBar, { BULK_CHANGED } from "./Activity";
import SiteHeader from "./SiteHeader";
import YouTube from "./YouTube";
import "./interviews.css";
import "./bulk.css";

type Batch = NonNullable<Bulk["batch"]>;

const going = (b: Batch | null) => !!b && ["queued", "running"].includes(b.state);
const outcome = (v: Batch["videos"][number]) =>
  v.state === "loaded"
    ? v.by_voice
      ? "Named by voice"
      : "Named by a person"
    : v.state === "review"
      ? "Waiting for a person"
      : (STATES[v.state] ?? v.state);

export default function BulkPage() {
  const { account, signIn } = useAccount();
  return (
    <div className="review-page" lang="en">
      <SiteHeader>
        <a href="?p=review">Interview review</a>
        <a href="?p=interviu">Public page</a>
        {account?.is_admin && <PublishButton />}
        {account?.is_admin && <RestartButton />}
      </SiteHeader>
      <main>
        {account && !account.is_admin && (
          <p className="mt-7">
            This page is for administrators.{" "}
            {!account.signed_in && (
              <button type="button" className="plain" onClick={signIn}>
                Sign in
              </button>
            )}
          </p>
        )}
        {account?.is_admin && <Content />}
      </main>
      {account?.is_admin && <ActivityBar />}
    </div>
  );
}

function Content() {
  const { value: bulk, problem, reload } = useLive<Bulk>("/bulk", (b) => going(b.batch));
  useEffect(() => {
    const changed = () => void reload();
    window.addEventListener(BULK_CHANGED, changed);
    return () => window.removeEventListener(BULK_CHANGED, changed);
  }, [reload]);
  if (!bulk) return problem ? <p role="alert">{problem}</p> : <p className="mt-7">Loading…</p>;
  return (
    <>
      <h1>Automatic voice naming</h1>
      {!bulk.available ? (
        <p>The recordings and voice profiles are kept only on the computer that prepares them. Open this page there.</p>
      ) : (
        <>
          <p className="note">
            A voice is named by itself when it scores high and clearly ahead of every other MP. A lower score is enough for an MP the title names. {bulk.ready} MPs have a
            voice profile to compare with. Everything else waits for a person.
          </p>
          {problem && <p role="alert">{problem}</p>}
          {bulk.stopped_by.length > 0 && (
            <div role="alert" className="review-alert">
              Automatic naming is off: a name was wrong. Say whose voice it is to settle it:{" "}
              {bulk.stopped_by.map((id) => (
                <a key={id} href={videoUrl(id)}>
                  {id}
                </a>
              ))}
            </div>
          )}
          <Run bulk={bulk} reload={reload} />
          <Check named={bulk.named} reload={reload} />
        </>
      )}
    </>
  );
}

function Run({ bulk, reload }: { bulk: Bulk; reload: () => Promise<unknown> }) {
  const [count, setCount] = useState("30");
  const { busy, problem, run } = useChange(reload);
  const batch = bulk.batch;
  const live = going(batch);
  const done =
    batch?.videos.filter(
      (v) => !["queued", "downloading", "transcribing", "separating", "loading"].includes(v.state),
    ) ?? [];
  const now = live ? batch?.videos.find((v) => !done.includes(v)) : undefined;
  const of = (test: (v: Batch["videos"][number]) => boolean) => done.filter(test).length;
  const wanted = Number(count);
  return (
    <section>
      <h2>{live ? "Preparing videos" : "Prepare videos in bulk"}</h2>
      {!live && (
        <form
          className="review-row"
          onSubmit={(e) => {
            e.preventDefault();
            void run(() => changeReview("/bulk", { count: wanted }));
          }}
        >
          <label>
            How many videos
            <input
              type="number"
              required
              min={1}
              max={bulk.most}
              value={count}
              onChange={(e) => setCount(e.target.value)}
            />
          </label>
          <button type="submit" className="primary" disabled={busy || !bulk.waiting || bulk.stopped_by.length > 0}>
            Start
          </button>
          <span className="note">{bulk.waiting} waiting. Newest first, one at a time, on this computer.</span>
        </form>
      )}
      {problem && <p role="alert">{problem}</p>}
      {batch && (
        <>
          {live && (
            <div className="bulk-progress">
              <progress value={done.length} max={batch.count} aria-label="Videos prepared" />
              <span>
                {done.length} of {batch.count}
              </span>
              <button
                type="button"
                disabled={busy || batch.stopping}
                onClick={() => void run(() => changeReview("/bulk", {}, "DELETE"))}
              >
                {batch.stopping ? "Stopping after this video…" : "Stop after this video"}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void run(() => changeReview("/bulk?now=true", {}, "DELETE"))}
              >
                Stop now
              </button>
            </div>
          )}
          {now && (
            <p>
              Now: <span lang="lt">{now.title}</span> · {STATES[now.state] ?? now.state}
              {now.stage && ` (${now.stage})`}
              {now.progress &&
                now.progress.total > 0 &&
                ` · ${Math.round((100 * now.progress.done) / now.progress.total)}%`}
            </p>
          )}
          {!live && (
            <p>
              Last run: {done.length} of {batch.count} prepared
              {batch.reason && `. It ended early: ${batch.reason}`}.
            </p>
          )}
          {done.length > 0 && (
            <details className="bulk-results">
              <summary>
                {of((v) => v.state === "loaded")} in the knowledge base · {of((v) => v.state === "review")} waiting for
                a person · {of((v) => v.state === "failed")} failed
              </summary>
              <ul className="review-list">
                {done.map((v) => (
                  <li key={v.video_id}>
                    <a href={videoUrl(v.video_id)} lang="lt">
                      {v.title}
                    </a>
                    <span className="interviews-facts">{outcome(v)}</span>
                    {v.state === "failed" && <small>{v.error}</small>}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
    </section>
  );
}

function Check({ named, reload }: { named: AutoVideo[]; reload: () => Promise<unknown> }) {
  const [picked, setPicked] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  // Only once something here was pressed may a player start with sound.
  const [pressed, setPressed] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const { busy, problem, run } = useChange(reload);
  const left = named.filter((v) => v.needs_check);
  // The list is loaded again while a run goes on and grows at the top: keep the
  // video on the screen where it is.
  const held = useRef<string | null>(null);
  const video =
    named.find((v) => v.video_id === picked) ?? left.find((v) => v.video_id === held.current) ?? left[0] ?? null;
  held.current = video?.video_id ?? null;
  const shown = all ? named : left;

  function open(id: string | null) {
    setPressed(true);
    setPicked(id);
  }
  function following(id: string) {
    const at = left.findIndex((v) => v.video_id === id);
    return left[at + 1]?.video_id ?? left.find((v) => v.video_id !== id)?.video_id ?? null;
  }
  async function answer(v: AutoVideo, path: string) {
    const next = following(v.video_id);
    if (await run(() => changeReview(`/${encodeURIComponent(v.video_id)}/${path}`))) {
      open(next);
      heading.current?.focus();
    }
  }

  return (
    <section>
      <h2 ref={heading} tabIndex={-1}>
        Check by ear: {left.length} left
      </h2>
      {!named.length && <p>Nothing has been named by voice yet. Videos appear here as the run names them.</p>}
      {named.length > 0 && !left.length && <p>All checked.</p>}
      <p className="note">Once you have confirmed an MP's voice in 3 interviews, you are not asked about them again.</p>
      {problem && <p role="alert">{problem}</p>}
      {named.length > 0 && (
        <div className="bulk-check">
          {video && (
            <Player
              key={video.video_id}
              video={video}
              busy={busy}
              autoplay={pressed}
              onRight={() => void answer(video, "auto-right")}
              onWrong={() =>
                void confirmed(
                  "Is a name wrong? The interview is taken out, and automatic naming stops until you say whose voice it is.",
                  "Yes, a name is wrong",
                ).then((yes) => {
                  if (yes) void answer(video, "auto-wrong");
                })
              }
              onSkip={
                left.some((v) => v.video_id !== video.video_id) ? () => open(following(video.video_id)) : undefined
              }
            />
          )}
          <div className="bulk-list">
            <label className="check">
              <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />
              Show all
            </label>
            <ul>
              {shown.map((v) => (
                <li key={v.video_id}>
                  <button type="button" aria-current={v.video_id === video?.video_id} onClick={() => open(v.video_id)}>
                    <strong>
                      {v.checked && "✓ "}
                      {v.passages.map((p) => p.name).join(", ")}
                    </strong>
                    <span lang="lt">{v.title}</span>
                    <small>{[v.channel, v.published].filter(Boolean).join(" · ")}</small>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </section>
  );
}

function Player({
  video,
  busy,
  autoplay,
  onRight,
  onWrong,
  onSkip,
}: {
  video: AutoVideo;
  busy: boolean;
  autoplay: boolean;
  onRight: () => void;
  onWrong: () => void;
  onSkip?: () => void;
}) {
  const [at, setAt] = useState(0);
  const [play, setPlay] = useState(autoplay);
  const passage = video.passages[at];
  if (!passage) return <p>No passage to check was found.</p>;
  return (
    <div className="bulk-player">
      <YouTube
        key={at}
        id={video.video_id}
        title={`${passage.name}: ${video.title}`}
        start={passage.start}
        end={passage.end}
        autoplay={play}
      />
      {video.passages.length > 1 && (
        <div className="review-row" role="group" aria-label="Who to listen to">
          {video.passages.map((p, i) => (
            <button
              key={p.mp_id}
              type="button"
              aria-pressed={i === at}
              onClick={() => {
                setPlay(true);
                setAt(i);
              }}
            >
              {p.name}
            </button>
          ))}
        </div>
      )}
      <h3>Is this {passage.name}?</h3>
      <p className="interviews-facts">
        Match {passage.score.toFixed(2)} · {clock(passage.start)}–{clock(passage.end)} ·{" "}
        <Out href={passage.url}>Open on YouTube ↗</Out>
      </p>
      <blockquote lang="lt">{passage.text.length > 280 ? `${passage.text.slice(0, 280)}…` : passage.text}</blockquote>
      <div className="review-row">
        {!video.checked && (
          <button type="button" className="primary" disabled={busy} onClick={onRight}>
            {video.passages.length > 1 ? "Yes, all names are right" : "Yes"}
          </button>
        )}
        <button type="button" disabled={busy} onClick={onWrong}>
          No, someone else
        </button>
        {onSkip && (
          <button type="button" className="plain" onClick={onSkip}>
            Skip
          </button>
        )}
      </div>
    </div>
  );
}
