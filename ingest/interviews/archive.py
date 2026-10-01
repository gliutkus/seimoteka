"""The harvested YouTube archive: transcribed videos and their review state."""

from __future__ import annotations

from .. import transcripts, youtube
from . import audio, jobs, store

# The harvest's guess at who appears in each transcribed video, from its title and
# description (ingest.youtube), is youtube.ROOT / PARTICIPANTS: unreviewed
# candidates, never an attribution. Videos a person checked and found no MP
# speaking in are JOBS / NO_MP: {video id: {"at", "note"}}.
PARTICIPANTS = "participants.json"
HARVESTED_VERSION = 2  # raise when harvested() gains or changes fields
NO_MP = "no_mp.json"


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
                "mentioned": sorted(
                    {e["mp"] for e in guess.get("evidence") or []} - set(appearing)
                ),
                "transcribed": audio.existing_transcript(video_id) is not None,
                "unusable": bool(trimmed.get("dropped")),
            }
        )
    # Candidates first, newest first within them; undated videos last.
    videos.sort(key=lambda v: v["published"] or "", reverse=True)
    return sorted(videos, key=lambda v: not v["candidates"])


def review_states(videos: list[dict]) -> dict[str, str]:
    """Where each video stands: "todo", its job's state, "no_mp" when a person
    found no MP speaking in it, or "unusable" when trimming dropped its transcript."""
    job_states = {job["video_id"]: job["state"] for job in jobs.all_jobs()}
    no_mp = youtube.read(jobs.JOBS / NO_MP) or {}
    states = {}
    for video in videos:
        vid = video["video_id"]
        if vid in job_states:
            states[vid] = job_states[vid]
        elif vid in no_mp:
            states[vid] = "no_mp"
        elif video["unusable"]:
            states[vid] = "unusable"
        else:
            states[vid] = "todo"
    return states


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
