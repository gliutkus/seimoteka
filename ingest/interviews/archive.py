"""The harvested YouTube archive: transcribed videos and their review state."""

from __future__ import annotations

from .. import appearances, transcripts, youtube
from . import audio, jobs, store

# The harvest's guess at who appears in each transcribed video, from its title and
# description (ingest.youtube), is youtube.ROOT / PARTICIPANTS: unreviewed
# candidates, never an attribution. Videos a person checked and found no MP
# speaking in are JOBS / NO_MP: {video id: {"at", "note"}}.
PARTICIPANTS = "participants.json"
HARVESTED_VERSION = 3  # raise when harvested() gains or changes fields
NO_MP = "no_mp.json"
# Videos whose work a person deleted: {video id: {"at"}}. They are not prepared again.
SKIPPED = "skipped.json"


def harvested() -> list[dict]:
    """The videos the harvest transcribed, with the MPs their metadata names as
    appearing and the date each was published: those naming an MP first, newest
    first. It reads every video's files, so the
    page caches it; review_states() says where each stands."""
    guesses = youtube.read(youtube.ROOT / PARTICIPANTS) or {}
    videos = []
    for video_id, guess in guesses.items():
        meta = youtube.read(youtube.ROOT / "videos" / f"{video_id}.json") or {}
        page = youtube.read(youtube.ROOT / "descriptions" / f"{video_id}.json") or {}
        trimmed = youtube.read(transcripts.TRIMMED / f"{video_id}.json") or {}
        appearing = guess.get("appearing") or []
        uploaded = page.get("upload_date") or ""
        videos.append(
            {
                "video_id": video_id,
                "url": jobs.watch_url(video_id),
                "title": meta.get("title") or page.get("title") or video_id,
                "channel": meta.get("channel") or page.get("channel") or "",
                "published": (
                    f"{uploaded[:4]}-{uploaded[4:6]}-{uploaded[6:8]}"
                    if len(uploaded) == 8
                    else None
                ),
                "duration": meta.get("duration") or page.get("duration"),
                "evidence": guess.get("status") or "",
                "candidates": appearing,
                "hosts": appearances.hosts({**meta, **page}),
                "mentioned": sorted(
                    {e["mp"] for e in guess.get("evidence") or []} - set(appearing)
                ),
                "transcribed": audio.existing_transcript(video_id) is not None,
                "unusable": bool(trimmed.get("dropped")),
            }
        )
    # Where the description names no host, the channel's usual one is the guess.
    usual = appearances.usual_hosts([(v["channel"], v["hosts"]) for v in videos])
    for v in videos:
        if not v["hosts"] and v["channel"] in usual:
            v["hosts"] = [usual[v["channel"]]]
    # Candidates first, newest first within them; undated videos last.
    videos.sort(key=lambda v: v["published"] or "", reverse=True)
    return sorted(videos, key=lambda v: not v["candidates"])


def review_states(videos: list[dict]) -> dict[str, str]:
    """Where each video stands: "todo", its job's state, "no_mp" when a person
    found no MP speaking in it, "skipped" when a person deleted its work, or
    "unusable" when trimming dropped its transcript."""
    job_states = {job["video_id"]: job["state"] for job in jobs.all_jobs()}
    no_mp = youtube.read(jobs.JOBS / NO_MP) or {}
    skipped = youtube.read(jobs.JOBS / SKIPPED) or {}
    states = {}
    for video in videos:
        vid = video["video_id"]
        if vid in job_states:
            states[vid] = job_states[vid]
        elif vid in no_mp:
            states[vid] = "no_mp"
        elif vid in skipped:
            states[vid] = "skipped"
        elif video["unusable"]:
            states[vid] = "unusable"
        else:
            states[vid] = "todo"
    return states


def waiting(
    videos: list[dict], states: dict[str, str], members: dict[str, int]
) -> list[dict]:
    """The videos that can be prepared for review, in the archive's order: not
    started, not marked or skipped, not dropped by trimming, and naming at least one
    MP of the roster as appearing. The order is by date only, never by who appears."""
    return [
        v
        for v in videos
        if states.get(v["video_id"]) == "todo"
        and any(name in members for name in v["candidates"])
    ]


def prepare(
    video: dict, members: dict[str, int], *, launch_worker: bool = True
) -> dict:
    """Start a harvested video's job with its candidate MPs and its host as the
    people who speak. They are only a guess: the reviewer adds or drops people, and
    no voice gets a name until a person assigns it."""
    mps = [name for name in video["candidates"] if name in members]
    return jobs.start(
        video["url"],
        jobs.participants(members, mps, hosts_of(video, members)),
        launch_worker=launch_worker,
    )


def hosts_of(video: dict, members: dict[str, int]) -> list[str]:
    """The video's likely hosts who are not MPs: an MP is chosen from the roster."""
    mps = {name.casefold() for name in members}
    return [name for name in video.get("hosts") or [] if name.casefold() not in mps]


def mark_no_mp(video_id: str, note: str = "") -> None:
    """Record that a person checked the video and found no MP speaking in it."""
    job = jobs.read_job(video_id)
    if job and jobs.refresh(job)["state"] in (*jobs.RUNNING, "loaded"):
        raise ValueError("a running or loaded job cannot be marked")
    marked = youtube.read(jobs.JOBS / NO_MP) or {}
    marked[video_id] = {"at": jobs.now(), "note": note.strip()}
    youtube.save(jobs.JOBS / NO_MP, marked)
    if job:
        store.forget(video_id)


def unmark_no_mp(video_id: str) -> None:
    marked = youtube.read(jobs.JOBS / NO_MP) or {}
    if marked.pop(video_id, None) is not None:
        youtube.save(jobs.JOBS / NO_MP, marked)


def skip(video_id: str) -> None:
    """Delete a video's work and remember it, so that no run prepares it again."""
    store.forget(video_id)
    skipped = youtube.read(jobs.JOBS / SKIPPED) or {}
    skipped[video_id] = {"at": jobs.now()}
    youtube.save(jobs.JOBS / SKIPPED, skipped)


def unskip(video_id: str) -> None:
    skipped = youtube.read(jobs.JOBS / SKIPPED) or {}
    if skipped.pop(video_id, None) is not None:
        youtube.save(jobs.JOBS / SKIPPED, skipped)
