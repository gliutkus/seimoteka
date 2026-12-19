"""Interview jobs: links, the people named, and job.json state and processes."""

from __future__ import annotations

import fcntl
import os
import re
import subprocess
import sys
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import config, progress, youtube

JOBS = youtube.ROOT / "interviews"
RUNNING = ("queued", "downloading", "transcribing", "separating", "loading")
STALE_START = 300  # seconds a queued job may wait for its worker to report in

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}
NAME = re.compile(r"[^\W\d_](?:[^\W\d_]|[ .'’-])*")
ROSTER_SQL = (
    "SELECT id, first_name || ' ' || last_name FROM mps ORDER BY last_name, first_name"
)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def clock(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 3600}:{whole // 60 % 60:02}:{whole % 60:02}"


def video_id_of(link: str) -> str:
    """The video id in a YouTube link: watch?v=, youtu.be/, /live/, /shorts/ or
    /embed/."""
    parsed = urlparse(link.strip())
    if parsed.scheme not in ("http", "https") or parsed.hostname not in YOUTUBE_HOSTS:
        raise ValueError("not a YouTube link")
    parts = [p for p in parsed.path.split("/") if p]
    if parsed.hostname == "youtu.be":
        candidate = parts[0] if parts else ""
    elif parts == ["watch"]:
        candidate = parse_qs(parsed.query).get("v", [""])[0]
    elif len(parts) >= 2 and parts[0] in ("live", "shorts", "embed"):
        candidate = parts[1]
    else:
        candidate = ""
    if not VIDEO_ID.fullmatch(candidate):
        raise ValueError("the link names no video")
    return candidate


def watch_url(video_id: str, seconds: float | None = None) -> str:
    url = f"https://www.youtube.com/watch?v={video_id}"
    return f"{url}&t={int(seconds)}s" if seconds else url


def roster(conn) -> dict[str, int]:
    """MPs of the term by full name."""
    return {name: mp_id for mp_id, name in conn.execute(ROSTER_SQL)}


def participants(
    members: dict[str, int], mps: list[str], others: list[str]
) -> list[dict]:
    """The people who speak: MPs chosen by their roster name, others by a typed name."""
    people, seen = [], set()
    folded = {name.casefold() for name in members}
    for name in mps:
        if name not in members:
            raise ValueError(f"not an MP of this term: {name}")
        people.append({"name": name, "mp_id": members[name]})
    for text in others:
        name = " ".join(text.split())
        if not name:
            continue
        if not (2 <= len(name) <= 80 and NAME.fullmatch(name)):
            raise ValueError(f"not a name: {text!r}")
        if name.casefold() in folded:
            raise ValueError(f"{name} is an MP: choose them from the list of MPs")
        people.append({"name": name, "mp_id": None})
    for person in people:
        if person["name"].casefold() in seen:
            raise ValueError(f"{person['name']} is named twice")
        seen.add(person["name"].casefold())
    if not people:
        raise ValueError("name at least one person who speaks in the video")
    return people


def job_dir(video_id: str) -> Path:
    if not VIDEO_ID.fullmatch(video_id):
        raise ValueError(f"not a video id: {video_id!r}")
    return JOBS / video_id


def read_job(video_id: str) -> dict | None:
    return youtube.read(job_dir(video_id) / "job.json")


def save_job(job: dict) -> dict:
    job["updated_at"] = now()
    youtube.save(job_dir(job["video_id"]) / "job.json", job)
    return job


def update(job: dict, **fields) -> dict:
    job.update(fields)
    return save_job(job)


def enter(job: dict, state: str, stage: str = "", **fields) -> dict:
    """Move a job to its next state, timing each state as a step."""
    return update(
        job, state=state, stage=stage, **progress.begin(job, state, now()), **fields
    )


def reporter(job: dict, unit: str):
    """A (done, total) callback that records the running step's progress."""
    return progress.throttled(lambda state: update(job, progress=state), unit)


def all_jobs() -> list[dict]:
    if not JOBS.exists():
        return []
    found = [youtube.read(path) for path in JOBS.glob("*/job.json")]
    return sorted(
        (refresh(job) for job in found if job),
        key=lambda j: j["created_at"],
        reverse=True,
    )


def alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def refresh(job: dict) -> dict:
    """A job whose worker died, or never started, stops waiting for it."""
    if job["state"] not in RUNNING:
        return job
    if job.get("pid"):
        if alive(job["pid"]):
            return job
    else:
        updated = datetime.fromisoformat(job["updated_at"])
        if (datetime.now(UTC) - updated).total_seconds() < STALE_START:
            return job
    reviewable = (job_dir(job["video_id"]) / "utterances.json").exists()
    back = "review" if job["state"] == "loading" and reviewable else "failed"
    return update(
        job, state=back, stage="", pid=None, error="the step stopped before it finished"
    )


def start(
    link: str,
    people: list[dict],
    *,
    voices: int | None = None,
    launch_worker: bool = True,
) -> dict:
    video_id = video_id_of(link)
    existing = read_job(video_id)
    if existing and refresh(existing)["state"] in RUNNING:
        raise ValueError("this video is already being processed")
    if existing and existing["state"] == "loaded":
        raise ValueError("this video is already in the knowledge base; remove it first")
    if voices is not None and not 1 <= voices <= 10:
        raise ValueError("the number of voices must be between 1 and 10")
    job_dir(video_id).mkdir(parents=True, exist_ok=True)
    job = save_job(
        {
            "video_id": video_id,
            "url": watch_url(video_id),
            "state": "queued",
            "stage": "",
            "participants": people,
            "voices_expected": voices,
            "created_at": now(),
            "error": None,
            "pid": None,
        }
    )
    if launch_worker:
        launch(video_id, "run")
    return job


COMMANDS = frozenset({"run", "load"})


def launch(video_id: str, command: str, *extra: str) -> None:
    """Run a step in its own process, so it outlives the page that started it. The
    worker records its own pid; the page never writes the job after launching."""
    if command not in COMMANDS:
        raise ValueError(f"unsupported interview command: {command!r}")
    with (job_dir(video_id) / f"{command}.log").open("a") as log:
        proc = subprocess.Popen(
            [sys.executable, "-m", "ingest.interviews", command, video_id, *extra],
            cwd=config.ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    threading.Thread(target=proc.wait, daemon=True).start()


@contextmanager
def held(path: Path, job: dict, waiting: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            update(job, stage=waiting)
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield
