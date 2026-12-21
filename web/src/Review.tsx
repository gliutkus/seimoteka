// Review of YouTube interviews (?p=review): the videos found, and
// for one of them (&video=<id>) its voices, each with clips to listen to and the
// person it belongs to. In English, like the statistics.
// The recordings exist only on the computer that prepared them, so elsewhere the
// page says so (api/interviews.py).
import { type FormEvent, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { useAccount } from "./account";
import {
  ApiError,
  type ArchiveVideo,
  changeReview,
  clipUrl,
  getReview,
  suggestVoices,
  type Recurring,
  type ReviewOverview,
  type ReviewVideo,
} from "./api/client";
import { confirmed } from "./confirm";
import { clock } from "./Interviews";
import LoadingLines from "./LoadingLines";
import PublishButton from "./Publish";
import RestartButton from "./Restart";
import ActivityBar from "./Activity";
import SiteHeader from "./SiteHeader";
import YouTube from "./YouTube";
import "./interviews.css";

type Job = NonNullable<ReviewVideo["job"]>;

const RUNNING = ["queued", "downloading", "transcribing", "separating", "loading"];
export const STATES: Record<string, string> = {
  todo: "Not started",
  queued: "In the queue",
  downloading: "Downloading",
  transcribing: "Writing down the speech",
  separating: "Splitting by voice",
  review: "Waiting for names",
  loading: "Adding to the knowledge base",
  loaded: "In the knowledge base",
  failed: "Failed",
  no_mp: "No MP speaks",
  skipped: "Skipped",
  unusable: "Transcript unusable",
};
const FILTERS: Record<string, string[] | null> = {
  "Not started": ["todo"],
  "Started, not added": [...RUNNING, "review", "failed"],
  "In the knowledge base": ["loaded"],
  "No MP speaks": ["no_mp"],
  Skipped: ["skipped"],
  "Transcript unusable": ["unusable"],
  All: null,
};
const SEARCH_STEPS: Record<string, string> = {
  roster: "Updating the list of MPs",
  search: "Searching YouTube",
  describe: "Reading the new videos' pages",
  guess: "Guessing which MPs take part",
};
const PAGE = 25;
const POLL = 3000;

const minutes = (seconds: number) =>
  seconds < 60 ? `${Math.round(seconds)} s` : `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`;
export const videoUrl = (id: string) => `?p=review&video=${encodeURIComponent(id)}`;
const moment = (id: string, start: number) =>
  `https://www.youtube.com/watch?v=${encodeURIComponent(id)}&t=${Math.floor(start)}s`;
const message = (e: unknown) => (e instanceof ApiError ? e.message : "That did not work. Please try again.");
const safeHref = (href: string) => (/^https?:\/\//i.test(href) ? href : undefined);

export function Out({ href, children }: { href: string; children: ReactNode }) {
  const safe = safeHref(href);
  if (!safe) return <span>{children}</span>;
  return (
    <a href={safe} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  );
}

/** Loads from the API, again every few seconds while `running` says so. */
export function useLive<T>(path: string, running: (value: T) => boolean) {
  const [value, setValue] = useState<T | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const seq = useRef(0);
  const reload = useCallback(() => {
    const id = ++seq.current;
    return getReview<T>(path).then(
      (found) => {
        if (id !== seq.current) return;
        setValue(found);
        setProblem(null);
      },
      (e) => {
        if (id !== seq.current) return;
        setProblem(message(e));
      },
    );
  }, [path]);
  const live = value !== null && running(value);
  useEffect(() => {
    setValue(null);
    setProblem(null);
    void reload();
    return () => {
      seq.current += 1;
    };
  }, [reload]);
  useEffect(() => {
    if (!live) return;
    const tick = () => {
      if (document.visibilityState !== "hidden") void reload();
    };
    const timer = setInterval(tick, POLL);
    return () => clearInterval(timer);
  }, [live, reload]);
  return { value, problem, reload };
}

/** One change at a time: the buttons wait, and a refusal is shown. */
export function useChange(after: () => Promise<unknown>) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const run = async (change: () => Promise<unknown>): Promise<boolean> => {
    if (busy) return false;
    setBusy(true);
    setProblem(null);
    try {
      await change();
      await after();
      return true;
    } catch (e) {
      setProblem(message(e));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { busy, problem, run };
}

export default function ReviewPage({ video }: { video: string | null }) {
  const { account, signIn } = useAccount();
  const admin = account?.is_admin;
  const allowed = admin || account?.is_reviewer;
  return (
    <div className="review-page" lang="en">
      <SiteHeader>
        <a href="?p=interviu">Public page</a>
        {admin && <a href="?p=bulk">Automatic naming</a>}
        {admin && <a href="?p=admin">Statistics</a>}
        {admin && <PublishButton />}
        {admin && <RestartButton />}
      </SiteHeader>
      <main>
        {account && !allowed && (
          <p className="mt-7">
            This page is for administrators and voice reviewers.{" "}
            {!account.signed_in && (
              <button type="button" className="plain" onClick={signIn}>
                Sign in
              </button>
            )}
          </p>
        )}
        {allowed && <Operator video={video} />}
      </main>
      {admin && <ActivityBar />}
    </div>
  );
}

const busyOverview = (o: ReviewOverview) =>
  o.jobs.some((j) => RUNNING.includes(j.state)) || ["queued", "running"].includes(o.search?.state ?? "");

function Operator({ video }: { video: string | null }) {
  const { value: overview, problem, reload } = useLive<ReviewOverview>("", busyOverview);
  if (problem && !overview) return <p role="alert">{problem}</p>;
  if (!overview) return <p className="mt-7">Loading…</p>;
  if (!overview.available)
    return (
      <>
        <h1>Interview review</h1>
        <p>
          The recordings and voice profiles are kept only on the computer that prepares them, and this is not it. Open
          this page there.
        </p>
      </>
    );
  return (
    <>
      <datalist id="mps">
        {overview.mps.map((name) => (
          <option key={name} value={name} />
        ))}
      </datalist>
      {video ? <Video id={video} overview={overview} /> : <List overview={overview} reload={reload} />}
    </>
  );
}

// ------------------------------------------------------------------ the list

function List({ overview, reload }: { overview: ReviewOverview; reload: () => Promise<unknown> }) {
  const { account } = useAccount();
  const of = (...states: string[]) => overview.jobs.filter((j) => states.includes(j.state));
  const running = of(...RUNNING);
  const waiting = of("review");
  if (!account?.is_admin)
    return (
      <>
        <h1>Voice review</h1>
        <p>Listen to each clip and save the speaker names for administrator approval.</p>
        <Jobs
          title="Prepared interviews"
          empty="No interviews are waiting for names."
          jobs={waiting}
          note={(j) => (j.names_saved ? "Names saved · awaiting approval" : j.people.join(", "))}
        />
      </>
    );
  const failed = of("failed");
  const loaded = of("loaded").sort((a, b) => Number(b.recheck) - Number(a.recheck));
  return (
    <>
      <h1>Interview review</h1>
      <p className="note">
        Interviews whose voices clearly match MPs are <a href="?p=bulk">named and added automatically</a>. The ones here
        scored too low for that: listen to each voice and say whose it is.
        {overview.tally &&
          ` Blind reviews only, excluding assisted reviews: ${overview.tally.run} of ${overview.tally.bar} in a row with no wrong name.`}
      </p>
      {running.length > 0 && <InProgress jobs={running} />}
      <Jobs
        title={`Waiting for names: ${waiting.length}`}
        empty="Nothing is waiting. Prepare some videos below."
        jobs={waiting}
        note={(j) =>
          `${j.voices} ${j.voices === 1 ? "voice" : "voices"} · ${j.names_saved ? "Names saved · " : ""}named in the title: ${j.people.join(", ")}`
        }
      />
      {failed.length > 0 && <Jobs title={`Failed: ${failed.length}`} jobs={failed} note={(j) => j.error ?? ""} />}
      <Archive overview={overview} reload={reload} />
      <ByLink />
      <RecurringVoices />
      <Jobs
        title={`In the knowledge base: ${loaded.length}`}
        empty="No interview has been added yet."
        jobs={loaded}
        note={(j) => (j.recheck ? "Worth another listen" : j.people.join(", "))}
      />
    </>
  );
}

const WORK = ["downloading", "transcribing", "separating"];

/** The video being worked on, with how far it is, then those waiting their turn. */
function InProgress({ jobs }: { jobs: ReviewOverview["jobs"] }) {
  const active = jobs.filter((j) => j.state !== "queued");
  const queued = jobs.filter((j) => j.state === "queued");
  return (
    <>
      {active.length > 0 && (
        <section>
          <h2>In progress</h2>
          <ul className="review-list">
            {active.map((j) => {
              const step = WORK.indexOf(j.state) + 1;
              const share = j.progress && j.progress.total > 0 ? Math.min(1, j.progress.done / j.progress.total) : null;
              return (
                <li key={j.video_id}>
                  <a href={videoUrl(j.video_id)} lang="lt">
                    {j.title}
                  </a>
                  <span className="interviews-facts">{[j.channel, j.published].filter(Boolean).join(" · ")}</span>
                  <div className="review-progress">
                    {/* Without a value the bar only shows that work goes on. */}
                    <progress value={share ?? undefined} max={1} aria-label={`${STATES[j.state]}: ${j.title}`} />
                    <small>
                      {step > 0 && `Step ${step} of ${WORK.length}: `}
                      {STATES[j.state]}
                      {share !== null ? ` · ${Math.round(share * 100)}%` : j.stage && ` · ${j.stage}`}
                    </small>
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
      )}
      {queued.length > 0 && (
        <Jobs title={`In the queue: ${queued.length}`} jobs={queued} note={(j) => j.people.join(", ")} />
      )}
    </>
  );
}

/** Which page of a long list is shown; a page past the end shows the last one. */
function usePage(total: number) {
  const [page, setPage] = useState(0);
  const last = Math.max(0, Math.ceil(total / PAGE) - 1);
  const at = Math.min(page, last);
  return { at, from: at * PAGE, to: (at + 1) * PAGE, last, setPage };
}

function Pager({ label, total, at, last, setPage }: { label: string; total: number } & ReturnType<typeof usePage>) {
  if (last === 0) return null;
  return (
    <nav className="review-pager" aria-label={`${label}: pages`}>
      <button type="button" disabled={at === 0} onClick={() => setPage(at - 1)}>
        Previous
      </button>
      <span>
        {at * PAGE + 1}–{Math.min(total, (at + 1) * PAGE)} of {total}
      </span>
      <button type="button" disabled={at === last} onClick={() => setPage(at + 1)}>
        Next
      </button>
    </nav>
  );
}

function Jobs({
  title,
  jobs,
  note,
  empty,
}: {
  title: string;
  jobs: ReviewOverview["jobs"];
  note: (job: ReviewOverview["jobs"][number]) => string;
  empty?: string;
}) {
  const page = usePage(jobs.length);
  return (
    <section>
      <h2>{title}</h2>
      {!jobs.length && <p>{empty}</p>}
      <ul className="review-list">
        {jobs.slice(page.from, page.to).map((j) => (
          <li key={j.video_id}>
            <a href={videoUrl(j.video_id)} lang="lt">
              {j.title}
            </a>
            <span className="interviews-facts">{[j.channel, j.published].filter(Boolean).join(" · ")}</span>
            <small>{note(j)}</small>
          </li>
        ))}
      </ul>
      <Pager label={title.split(":")[0]} total={jobs.length} {...page} />
    </section>
  );
}

function Archive({ overview, reload }: { overview: ReviewOverview; reload: () => Promise<unknown> }) {
  // A finished search adds videos, so the list is asked for again after it.
  const finished = overview.search?.finished_at ?? "";
  const [videos, setVideos] = useState<ArchiveVideo[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [state, setState] = useState("Not started");
  const [mp, setMp] = useState("");
  const [since, setSince] = useState("");
  const [words, setWords] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const { busy, problem, run } = useChange(reload);
  useEffect(() => {
    getReview<ArchiveVideo[]>("/videos").then(setVideos, () => setFailed(true));
  }, [finished]);

  const stands = (v: ArchiveVideo) => overview.states[v.video_id] ?? "todo";
  const wanted = FILTERS[state];
  const rows = (videos ?? []).filter(
    (v) =>
      (!wanted || wanted.includes(stands(v))) &&
      (!mp || v.candidates.includes(mp)) &&
      (!since || (v.published ?? "") >= since) &&
      v.title.toLowerCase().includes(words.trim().toLowerCase()),
  );
  const known = new Set(overview.mps);
  const canPrepare = (v: ArchiveVideo) => stands(v) === "todo" && v.candidates.some((name) => known.has(name));
  // Only what is on the screen can be prepared: a filter drops hidden choices.
  const chosen = rows.filter((v) => picked.includes(v.video_id) && canPrepare(v)).slice(0, 20);
  const next = chosen.length ? chosen : rows.filter(canPrepare).slice(0, 5);
  const names = [...new Set((videos ?? []).flatMap((v) => v.candidates))].sort((a, b) => a.localeCompare(b, "lt"));
  const page = usePage(rows.length);
  const { setPage } = page;
  useEffect(() => setPage(0), [state, mp, since, words, setPage]);
  const search = overview.search;
  const searching = ["queued", "running"].includes(search?.state ?? "");

  return (
    <section>
      <h2>Videos found on YouTube{videos && `: ${videos.length}`}</h2>
      <p>
        Videos whose title or description names an MP. That is only a guess at who speaks. Preparing one downloads the
        sound, writes down the speech and splits it by voice on this computer.
      </p>
      <div className="review-row">
        <button
          type="button"
          disabled={busy || searching || !!search?.minutes_to_wait}
          onClick={() => void run(() => changeReview("/search"))}
        >
          Find new videos
        </button>
        <span className="note">
          {searching
            ? `${SEARCH_STEPS[search?.step ?? ""] ?? "Starting"}${search?.progress ? `: ${search.progress.done} of ${search.progress.total}` : ""}…`
            : search?.state === "failed"
              ? `The last search failed: ${search.error}`
              : search?.finished_at
                ? `Last search ${search.finished_at.slice(0, 10)}: ${search.added} added.${search.minutes_to_wait ? ` You can search again in ${search.minutes_to_wait} min.` : ""}`
                : "Takes about 10–20 minutes."}
          {search?.cached_roster_as_of && (
            <>
              {" "}
              Using the saved MP list from {search.cached_roster_as_of} because Parliament blocked the refresh.
              {!!search.additional_voters?.length && (
                <>
                  {" "}
                  Recent parliamentary votes added these names to the search only —{" "}
                  {search.additional_voters.join(", ")}.
                </>
              )}
            </>
          )}
        </span>
      </div>
      <div className="review-row">
        <label>
          Show
          <select value={state} onChange={(e) => setState(e.target.value)}>
            {Object.keys(FILTERS).map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
        <label>
          MP in the title
          <select value={mp} onChange={(e) => setMp(e.target.value)}>
            <option value="">Anyone</option>
            {names.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
        <label>
          Published since
          <input type="date" value={since} onChange={(e) => setSince(e.target.value)} />
        </label>
        <label>
          Title contains
          <input type="search" value={words} onChange={(e) => setWords(e.target.value)} />
        </label>
      </div>
      {failed && <p role="alert">Could not load the videos.</p>}
      {problem && <p role="alert">{problem}</p>}
      {videos && (
        <>
          <div className="review-row">
            <button
              type="button"
              className="primary"
              disabled={busy || !next.length}
              onClick={() => {
                const ids = next.map((v) => v.video_id);
                void run(() => changeReview("/prepare", { video_ids: ids })).then((done) => done && setPicked([]));
              }}
            >
              {chosen.length ? `Prepare the ${chosen.length} selected` : `Prepare the next ${next.length}`}
            </button>
            <span className="note">{rows.length} shown. They are prepared one at a time.</span>
          </div>
          <div className="review-table">
            <table>
              <thead>
                <tr>
                  {["", "Video", "Published", "Length", "May speak", "Status"].map((name, i) => (
                    <th key={i} scope="col">
                      {name || <span className="sr-only">Select</span>}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.slice(page.from, page.to).map((v) => (
                  <tr key={v.video_id}>
                    <td>
                      {canPrepare(v) && (
                        <input
                          type="checkbox"
                          aria-label={`Select: ${v.title}`}
                          checked={picked.includes(v.video_id)}
                          onChange={(e) =>
                            setPicked((ids) =>
                              e.target.checked ? [...ids, v.video_id] : ids.filter((id) => id !== v.video_id),
                            )
                          }
                        />
                      )}
                    </td>
                    <td>
                      <a href={videoUrl(v.video_id)} lang="lt">
                        {v.title}
                      </a>
                      <div className="interviews-facts">{v.channel}</div>
                    </td>
                    <td>{v.published ?? "–"}</td>
                    <td>{v.duration ? `${Math.max(1, Math.round(v.duration / 60))} min` : "–"}</td>
                    <td>{v.candidates.join(", ") || "–"}</td>
                    <td>{STATES[stands(v)] ?? stands(v)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager label="Videos found on YouTube" total={rows.length} {...page} />
        </>
      )}
    </section>
  );
}

function ByLink() {
  const [link, setLink] = useState("");
  return (
    <section>
      <h2>Add a video by its link</h2>
      <label className="review-row">
        <span className="sr-only">YouTube link</span>
        <input
          type="url"
          className="w-full"
          placeholder="https://www.youtube.com/watch?v=…"
          value={link}
          onChange={(e) => setLink(e.target.value)}
        />
      </label>
      {link.trim() && <StartForm link={link} candidates={[]} />}
    </section>
  );
}

function RecurringVoices() {
  const [found, setFound] = useState<Recurring[]>([]);
  const load = useCallback(() => getReview<Recurring[]>("/recurring").then(setFound, () => setFound([])), []);
  useEffect(() => void load(), [load]);
  if (!found.length) return null;
  return (
    <section>
      <h2>Voices that keep coming back: {found.length}</h2>
      <p>
        Each is heard in several videos of one channel and is not a known MP's, so it is most likely the host. Once
        named, it is never suggested as an MP's. Untick any voice that is someone else's.
      </p>
      {found.map((r) => (
        <RecurringVoice key={r.voices.map((v) => v.video_id + v.voice).join()} found={r} onNamed={load} />
      ))}
    </section>
  );
}

function RecurringVoice({ found, onNamed }: { found: Recurring; onNamed: () => Promise<unknown> }) {
  const [off, setOff] = useState<string[]>([]);
  const [name, setName] = useState(found.names.length === 1 ? found.names[0] : "");
  const { busy, problem, run } = useChange(onNamed);
  const key = (v: Recurring["voices"][number]) => `${v.video_id} ${v.voice}`;
  function submit(event: FormEvent) {
    event.preventDefault();
    const voices = found.voices
      .filter((v) => !off.includes(key(v)))
      .map(({ video_id, voice }) => ({ video_id, voice }));
    void run(() => changeReview("/recurring", { name, voices }));
  }
  return (
    <details className="review-voice">
      <summary>
        {found.channel}: {found.episodes} videos, {minutes(found.seconds)}
        {found.names.length > 0 && ` · named before: ${found.names.join(", ")}`}
      </summary>
      <form onSubmit={submit}>
        {found.voices.map((v) => (
          <div key={key(v)} className="mt-2">
            <label className="check">
              <input
                type="checkbox"
                checked={!off.includes(key(v))}
                onChange={(e) => setOff((o) => (e.target.checked ? o.filter((k) => k !== key(v)) : [...o, key(v)]))}
              />
              <span>
                Voice {v.label}, {minutes(v.seconds)}: <span lang="lt">{v.title}</span>
              </span>
            </label>
            <Out href={moment(v.video_id, v.start)}>Listen from {clock(v.start)} ↗</Out>
          </div>
        ))}
        <div className="review-row">
          <label>
            Whose voice is it?
            <input list="mps" required maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <button type="submit" disabled={busy}>
            Confirm
          </button>
        </div>
        {problem && <p role="alert">{problem}</p>}
      </form>
    </details>
  );
}

// ------------------------------------------------------------------ one video

const busyVideo = (v: ReviewVideo) => RUNNING.includes(v.state);

/** The next video waiting for names after this one in the list, or the first. */
function nextWaiting(jobs: ReviewOverview["jobs"], id: string) {
  const at = jobs.findIndex((j) => j.video_id === id);
  return [...jobs.slice(at + 1), ...jobs.slice(0, Math.max(at, 0))].find((j) => j.state === "review");
}

function Video({ id, overview }: { id: string; overview: ReviewOverview }) {
  const { value: video, problem, reload } = useLive<ReviewVideo>(`/${encodeURIComponent(id)}`, busyVideo);
  const change = useChange(reload);
  const { busy, run } = change;
  const next = nextWaiting(overview.jobs, id);
  const job = video?.job;
  const state = video?.state;
  const path = `/${encodeURIComponent(id)}`;

  // Approved here: on to the next video, while this one loads. When the matcher
  // disagrees the state stays "review", and so does the page.
  const [approved, setApproved] = useState(false);
  const leaving = approved && (state === "loading" || state === "loaded");
  useEffect(() => {
    if (!leaving) return;
    let active = true;
    const go = (jobs: ReviewOverview["jobs"]) => {
      const then = nextWaiting(jobs, id);
      if (active) window.location.assign(then ? videoUrl(then.video_id) : "?p=review");
    };
    // Others may have been named or prepared since this page was opened.
    getReview<ReviewOverview>().then(
      (now) => go(now.jobs),
      () => go([]),
    );
    return () => {
      active = false;
    };
  }, [leaving, id]);

  const remove = async (question: string, yes: string, then: () => Promise<unknown>) => {
    if (await confirmed(question, yes)) await run(then);
  };
  const deleteJob = (
    <button
      type="button"
      disabled={busy}
      onClick={() =>
        void remove(
          "Delete this work? The recording and the voices found are deleted, and the video is not downloaded again.",
          "Delete",
          async () => {
            await changeReview(path, {}, "DELETE");
            window.location.assign("?p=review");
          },
        )
      }
    >
      Delete this work
    </button>
  );

  return (
    <>
      <a className="interviews-back" href="?p=review">
        ← All videos
      </a>
      {problem && !video && <p role="alert">{problem}</p>}
      {!video && !problem && <p>Loading…</p>}
      {video && (
        <>
          <h1 lang="lt">{video.title}</h1>
          <p className="interviews-facts">
            {[video.channel, video.published, video.duration && minutes(video.duration), STATES[video.state]]
              .filter(Boolean)
              .join(" · ")}
            {" · "}
            <Out href={video.url}>Watch on YouTube ↗</Out>
          </p>
          {video.mentioned.length > 0 && <p className="note">Only mentioned: {video.mentioned.join(", ")}</p>}
          {change.problem && (
            <p role="alert" className="review-alert">
              {change.problem}
            </p>
          )}
          {job?.error && <p className="review-alert">The last step failed: {job.error}</p>}

          {state !== "review" && !["loading", "loaded"].includes(video.state) && (
            <div className="review-video">
              <YouTube id={id} title={video.title} />
            </div>
          )}
          {state === "todo" && (
            <section>
              <h2>Who speaks?</h2>
              <p>
                Watch the beginning. The names are a guess from the title, the description and the channel's usual host:
                remove those who do not speak.
              </p>
              <StartForm
                link={video.url}
                candidates={[...video.candidates.filter((name) => overview.mps.includes(name)), ...video.hosts]}
                onStarted={reload}
              />
              <div className="review-row">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void run(() => changeReview(`${path}/no-mp`, {}, "PUT"))}
                >
                  No MP speaks in this video
                </button>
              </div>
            </section>
          )}
          {state === "no_mp" && (
            <section>
              <h2>No MP speaks in this video</h2>
              <div className="review-row">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void run(() => changeReview(`${path}/no-mp`, {}, "DELETE"))}
                >
                  Undo
                </button>
              </div>
            </section>
          )}
          {state === "skipped" && (
            <section>
              <h2>You deleted this video's work</h2>
              <p>It is skipped: automatic naming does not download it again.</p>
              <div className="review-row">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void run(() => changeReview(`${path}/skipped`, {}, "DELETE"))}
                >
                  Stop skipping it
                </button>
              </div>
            </section>
          )}
          {state === "unusable" && (
            <section>
              <h2>This transcript cannot be used</h2>
              <p>For example, the speech is not Lithuanian, or was not recognised reliably.</p>
            </section>
          )}
          {job && busyVideo(video) && <Steps job={job} queued={state === "queued"} />}
          {job && state === "review" && (
            // A new split starts the answers over.
            <Voices
              key={`${id}-${job.round}`}
              mps={overview.mps}
              id={id}
              title={video.title}
              job={job}
              change={change}
              deleteJob={deleteJob}
              onApproved={() => setApproved(true)}
            />
          )}
          {job && state === "failed" && (
            <section>
              <h2>This video could not be prepared</h2>
              <div className="review-row">
                <button
                  type="button"
                  className="primary"
                  disabled={busy}
                  onClick={() => void run(() => changeReview(`${path}/retry`))}
                >
                  Try again
                </button>
                {deleteJob}
              </div>
            </section>
          )}
          {job && state === "loaded" && (
            <section>
              <h2>In the knowledge base: {job.passages ?? 0} passages</h2>
              <ul className="review-list">
                {job.voices
                  .filter((v) => !v.short || v.person !== null)
                  .map((v) => (
                    <li key={v.voice}>
                      <span>
                        Voice {v.label}: {v.person === null ? "not named" : job.people[v.person].name}
                      </span>
                      <span className="interviews-facts">{minutes(v.seconds)}</span>
                    </li>
                  ))}
              </ul>
              {job.recheck.map((r) => (
                <p key={r.label} className="review-alert">
                  Voice {r.label} is worth another listen: <span lang="lt">{r.note}</span> To correct it, take the
                  interview out and review it again.
                </p>
              ))}
              <div className="review-row">
                <a href={`?interview=${id}`}>Open the public page</a>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void remove(
                      "Take this interview out of the knowledge base? Its voices must then be named again.",
                      "Take it out",
                      () => changeReview(`${path}/unload`),
                    )
                  }
                >
                  Take it out
                </button>
              </div>
            </section>
          )}
          {next && state !== "todo" && (
            <p className="mt-5">
              Next waiting for names:{" "}
              <a href={videoUrl(next.video_id)} lang="lt">
                {next.title}
              </a>
            </p>
          )}
        </>
      )}
    </>
  );
}

/** Who speaks in a video, and how many voices, before it is prepared. */
function StartForm({
  link,
  candidates,
  onStarted,
}: {
  link: string;
  candidates: string[];
  onStarted?: () => Promise<unknown>;
}) {
  const [people, setPeople] = useState(candidates);
  const [name, setName] = useState("");
  const [voices, setVoices] = useState("");
  const { busy, problem, run } = useChange(onStarted ?? (async () => {}));
  const typed = name.trim();
  const all = typed && !people.includes(typed) ? [...people, typed] : people;
  function add() {
    setPeople(all);
    setName("");
  }
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void run(async () => {
          await changeReview("/videos", {
            link,
            people: all,
            voices: voices ? Number(voices) : null,
          });
          if (!onStarted) window.location.reload();
        });
      }}
    >
      <ul className="review-people">
        {people.map((person) => (
          <li key={person}>
            {person}
            <button
              type="button"
              className="plain"
              aria-label={`Remove ${person}`}
              onClick={() => setPeople(people.filter((p) => p !== person))}
            >
              ×
            </button>
          </li>
        ))}
      </ul>
      <div className="review-row">
        <label>
          Add a person (an MP from the list, or the host)
          <input
            list="mps"
            maxLength={80}
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && typed) {
                e.preventDefault();
                add();
              }
            }}
          />
        </label>
        <button type="button" disabled={!typed} onClick={add}>
          Add
        </button>
        <label>
          People speaking, if you know
          <input type="number" min={1} max={10} value={voices} onChange={(e) => setVoices(e.target.value)} />
        </label>
        <button type="submit" className="primary" disabled={busy || !all.length}>
          Prepare
        </button>
      </div>
      {problem && <p role="alert">{problem}</p>}
    </form>
  );
}

function Steps({ job, queued }: { job: Job; queued: boolean }) {
  return (
    <section>
      <h2>{queued ? "In the queue" : "Working"}</h2>
      <p>This runs in the background: you can close the page.</p>
      <ul className="review-steps">
        {job.steps.map((s) => (
          <li key={s.name}>
            {s.finished ? "✓" : s.started ? "…" : "○"} {STATES[s.name] ?? s.name}
            {s.finished && s.started && ` · ${minutes((Date.parse(s.finished) - Date.parse(s.started)) / 1000)}`}
            {s.started && !s.finished && (
              <>
                {job.stage && ` · ${job.stage}`}
                {job.progress && job.progress.total > 0 && (
                  <progress value={job.progress.done} max={job.progress.total} aria-label={STATES[s.name]} />
                )}
              </>
            )}
          </li>
        ))}
      </ul>
      {!queued && <LoadingLines />}
    </section>
  );
}

const NOBODY = "nobody";

function speakerName(input: string, mps: string[]) {
  const name = input.trim().replace(/\s+/gu, " ");
  const mp = mps.find((m) => m.toLocaleLowerCase("lt") === name.toLocaleLowerCase("lt"));
  if (mp) return mp;
  return name.replace(/\p{L}+/gu, (word) => {
    const rest = word === word.toUpperCase() ? word.slice(1).toLowerCase() : word.slice(1);
    return word[0].toUpperCase() + rest;
  });
}

function Voices({
  mps,
  id,
  title,
  job,
  change,
  deleteJob,
  onApproved,
}: {
  mps: string[];
  id: string;
  title: string;
  job: Job;
  change: ReturnType<typeof useChange>;
  deleteJob: ReactNode;
  onApproved: () => void;
}) {
  // A manual answer always takes precedence over a suggestion.
  // After a load that failed, the answers given then are kept.
  const [chosen, setChosen] = useState<Record<string, string>>(() =>
    job.has_answers || job.voices.some((v) => v.person !== null)
      ? Object.fromEntries(job.voices.map((v) => [v.voice, v.person === null ? NOBODY : String(v.person)]))
      : job.voices.some((v) => !v.short)
        ? Object.fromEntries(job.voices.filter((v) => v.short).map((v) => [v.voice, NOBODY]))
        : {},
  );
  const [name, setName] = useState("");
  const admin = useAccount().account?.is_admin;
  const [saved, setSaved] = useState(false);
  const [listened, setListened] = useState(false);
  const [consent, setConsent] = useState(false);
  const [count, setCount] = useState(String(Math.min(Math.max(job.voices.length, job.people.length), 10)));
  const { busy, run } = change;
  const path = `/${encodeURIComponent(id)}`;
  const [offers, setOffers] = useState<Record<string, string>>({});
  const [unavailable, setUnavailable] = useState(false);
  useEffect(() => {
    if (!admin || job.listen_again || job.has_answers) return;
    let active = true;
    suggestVoices(id).then(
      (names) => {
        if (active) setOffers(names);
      },
      () => {
        if (active) setUnavailable(true);
      },
    );
    return () => {
      active = false;
    };
  }, [admin, id, job.listen_again, job.has_answers]);
  const suggested = (voice: string) => {
    const name = offers[voice];
    if (!name) return "";
    const index = job.people.findIndex((p) => p.name === name);
    return index < 0 ? "suggested" : String(index);
  };
  // Where the matcher named someone, the voices it did not name start as unknown.
  const preset = Object.keys(offers).length > 0;
  const selection = (voice: string) => chosen[voice] ?? (suggested(voice) || (preset ? NOBODY : ""));
  const unanswered = job.voices.filter((v) => !selection(v.voice));
  const voiceless = job.people.filter((_, i) => !job.voices.some((v) => selection(v.voice) === String(i)));

  // The second listen is confirmed again.
  const alert = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (!job.listen_again) return;
    setListened(false);
    alert.current?.scrollIntoView({ block: "center" });
  }, [job.listen_again]);

  const voices = () =>
    Object.fromEntries(
      job.voices.map(({ voice }) => {
        const value = selection(voice);
        return [voice, value === NOBODY || value === "suggested" ? null : Number(value)];
      }),
    );
  const accepted = Object.fromEntries(Object.entries(offers).filter(([voice]) => selection(voice) === "suggested"));

  // Scraps of speech are never asked about: they stay unnamed.
  const anyLong = job.voices.some((v) => !v.short);
  const long = job.voices.filter((v) => !v.short || !anyLong);

  // What the player shows. `turn` makes a second press start the clip again.
  const first = long[0]?.samples[0];
  const [playing, setPlaying] = useState({
    label: long[0]?.label,
    start: first?.start ?? 0,
    end: first?.end,
    on: false,
    turn: 0,
  });
  const cards = useRef<HTMLDivElement>(null);
  function play(label: string, s: { start: number; end: number }) {
    cards.current?.querySelectorAll("audio").forEach((a) => a.pause());
    setPlaying({
      label,
      start: s.start,
      end: s.end,
      on: true,
      turn: playing.turn + 1,
    });
  }
  // The recording's clip and the video do not talk over each other.
  const quiet = () => playing.on && setPlaying({ ...playing, on: false, turn: playing.turn + 1 });
  const card = (v: Job["voices"][number]) => (
    <div key={v.voice} className="review-voice">
      <h3>
        Voice {v.label}{" "}
        <span className="interviews-facts">
          {minutes(v.seconds)} · {Math.round(v.share * 100)}% of the speech · first heard at {clock(v.first)}
        </span>
      </h3>
      <ol>
        {v.samples.slice(0, 3).map((s) => (
          <li key={s.start}>
            <span>
              <button
                type="button"
                className="play"
                aria-label={`Play voice ${v.label} at ${clock(s.start)} in the video`}
                aria-pressed={playing.on && playing.label === v.label && playing.start === s.start}
                onClick={() => play(v.label, s)}
              >
                ▶ {clock(s.start)}
              </button>
              <span lang="lt">{s.text}</span>
            </span>
            {job.has_audio && (
              <audio
                controls
                preload="none"
                onPlay={quiet}
                src={clipUrl(id, s.start, s.end)}
                aria-label={`Voice ${v.label} at ${clock(s.start)}`}
              />
            )}
          </li>
        ))}
      </ol>
      <label>
        Whose voice is {v.label}?
        <select
          value={selection(v.voice)}
          onChange={(e) => {
            setSaved(false);
            setChosen({ ...chosen, [v.voice]: e.target.value });
          }}
        >
          <option value="" disabled>
            Choose…
          </option>
          {job.people.map((p, i) => (
            <option key={p.name} value={i}>
              {p.name}
              {p.mp_id !== null && " (MP)"}
            </option>
          ))}
          {suggested(v.voice) === "suggested" && <option value="suggested">{offers[v.voice]}</option>}
          <option value={NOBODY}>I do not know / someone else: leave unnamed</option>
        </select>
      </label>
      {offers[v.voice] && (
        <p className="note">
          Suggested by voice: <strong>{offers[v.voice]}</strong>
          {selection(v.voice) !== suggested(v.voice) && " · You changed this answer"}
        </p>
      )}
      {v.match && (
        <p className="note">
          Voice matching:{" "}
          {v.match.host
            ? `sounds like the host ${v.match.host}.`
            : v.match.named
              ? `suggests ${v.match.named}.`
              : v.match.closest.length
                ? "close to no MP."
                : "too little speech to compare."}
          {v.match.closest.length > 0 &&
            ` Closest: ${v.match.closest.map(([who, score]) => `${who} (${score.toFixed(2)})`).join(", ")}.`}
        </p>
      )}
    </div>
  );

  return (
    <>
      <section>
        <h2>Who speaks</h2>
        <ul className="review-people">
          {job.people.map((p) => (
            <li key={p.name}>
              {p.name}
              {p.mp_id !== null && " (MP)"}
            </li>
          ))}
        </ul>
        <form
          className="review-row"
          onSubmit={(event) => {
            event.preventDefault();
            void run(() => changeReview(`${path}/people`, { name: speakerName(name, mps) })).then(
              (done) => done && setName(""),
            );
          }}
        >
          <label>
            Someone missing? Add an MP from the list, or the host
            <input list="mps" required maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <button type="submit" disabled={busy || !name.trim()}>
            Add
          </button>
        </form>
      </section>

      <section>
        <h2>Voices</h2>
        <p>
          Listen to each voice and say whose it is. One person can have several voices. Leave a voice you do not know
          unnamed.
          {!job.has_audio && " The recording is no longer on this computer, so listen in the video."}
        </p>
        {Object.keys(offers).length > 0 && (
          <p>
            Suggested names are preselected, and the other voices are set to “I do not know”. Check each clip and change
            any incorrect answer. This review is excluded from blind tests.
          </p>
        )}
        {unavailable && <p>Suggestions unavailable. You can still name the voices manually.</p>}
        {job.listen_again && (
          <p ref={alert} role="alert" className="review-alert">
            Voice matching disagrees with one of your answers. Its suggestions are now shown under each voice. Please
            listen again and confirm: you decide, it only suggests.
          </p>
        )}
        <div className="review-voices">
          <div className="review-player">
            <YouTube
              key={playing.turn}
              id={id}
              title={title}
              start={playing.start}
              end={playing.end}
              autoplay={playing.on}
            />
            <p>
              {playing.label && `Voice ${playing.label} · `}
              {clock(playing.start)}
              {playing.end !== undefined && `–${clock(playing.end)}`} ·{" "}
              <Out href={moment(id, playing.start)}>Open on YouTube ↗</Out>
            </p>
          </div>
          <div ref={cards}>{long.map(card)}</div>
        </div>
        {job.unplaced_seconds > 0 && (
          <p>{minutes(job.unplaced_seconds)} of speech where voices overlap will have no speaker.</p>
        )}
        {preset && voiceless.length > 0 && (
          <p className="review-alert">No voice is named as: {voiceless.map((p) => p.name).join(", ")}.</p>
        )}
        <div className="mt-5 grid gap-2">
          <label className="check">
            <input type="checkbox" checked={listened} onChange={(e) => setListened(e.target.checked)} />I listened, and
            each voice is named correctly
          </label>
          {admin && job.needs_key_consent && (
            <label className="check">
              <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
              The OpenRouter key has no spending limit. Use it anyway (under a cent)
            </label>
          )}
        </div>
        <div className="review-row">
          <button
            type="button"
            className="primary"
            disabled={busy || !listened || unanswered.length > 0 || (!!admin && job.needs_key_consent && !consent)}
            onClick={() => {
              if (admin)
                void run(() =>
                  changeReview(`${path}/voices`, {
                    voices: voices(),
                    ...(Object.keys(accepted).length ? { accepted } : {}),
                    allow_unlimited: consent,
                  }),
                ).then((done) => done && onApproved());
              else void run(() => changeReview(`${path}/names`, { voices: voices() })).then(setSaved);
            }}
          >
            {admin ? "Add to the knowledge base" : "Save names"}
          </button>
          {saved && <span role="status">Names saved for administrator approval.</span>}
          {unanswered.length > 0 && (
            <span className="note">Still to answer: {unanswered.map((v) => v.label).join(", ")}</span>
          )}
        </div>
      </section>

      {admin && (
        <section>
          <h2>Voices mixed up?</h2>
          <p>If two people share a voice, or one person has too many, split the recording again.</p>
          <form
            className="review-row"
            onSubmit={(event) => {
              event.preventDefault();
              void run(() => changeReview(`${path}/separate`, { voices: Number(count) }));
            }}
          >
            <label>
              How many people you hear
              <input type="number" required min={1} max={10} value={count} onChange={(e) => setCount(e.target.value)} />
            </label>
            <button type="submit" disabled={busy}>
              Split again
            </button>
            {deleteJob}
          </form>
        </section>
      )}
    </>
  );
}
