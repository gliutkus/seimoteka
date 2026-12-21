"""Preparing many harvested videos in one run, for automatic voice naming.

One process takes the videos waiting in the archive's order, one after another and
at low priority. Each is downloaded, separated and, where the voice rule allows
(auto.py), named and loaded; the others wait for a person. The run records itself
in JOBS/bulk.json for the page. It ends early when someone asks for it, when a
person finds a wrong name, or when YouTube refuses several downloads in a row.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from datetime import UTC, datetime

from .. import config, youtube
from . import archive, auto, jobs, store

MOST = 100  # videos in one run
REFUSALS = 3  # failed downloads in a row that end the run
RUNNING = ("queued", "running")
# The error of a video cut short by stopping the run at once. It waits again.
CUT_SHORT = "the run was stopped"


def record() -> dict | None:
    """The last run; one whose process died is shown as stopped."""
    run = youtube.read(jobs.JOBS / "bulk.json")
    if not run or run["state"] not in RUNNING:
        return run
    if run.get("pid"):
        if jobs.alive(run["pid"]):
            return run
    else:
        waited = datetime.now(UTC) - datetime.fromisoformat(run["started_at"])
        if waited.total_seconds() < jobs.STALE_START:
            return run
    return save({**run, "state": "stopped", "reason": "the run ended unexpectedly"})


def save(run: dict) -> dict:
    youtube.save(jobs.JOBS / "bulk.json", run)
    return run


def stop_file():
    # Its own file: the page asks while the run writes its record.
    return jobs.JOBS / "bulk.stop"


def begin(count: int) -> dict:
    if not 1 <= count <= MOST:
        raise ValueError(f"prepare between 1 and {MOST} videos")
    last = record()
    if last and last["state"] in RUNNING:
        raise ValueError("a run is already going")
    jobs.JOBS.mkdir(parents=True, exist_ok=True)
    stop_file().unlink(missing_ok=True)
    for job in jobs.all_jobs():
        if job["state"] == "failed" and job.get("error") == CUT_SHORT:
            store.forget(job["video_id"])
    return save({"state": "queued", "count": count, "done": [], "current": None,
                 "started_at": jobs.now(), "finished_at": None, "pid": None,
                 "reason": None})  # fmt: skip


def start(count: int) -> dict:
    """Begin a run in its own process, which outlives the page that asked."""
    run = begin(count)
    with (jobs.JOBS / "bulk.log").open("a") as log:
        proc = subprocess.Popen(
            [sys.executable, "-m", "ingest.interviews", "prepare", str(count),
             "--begun"],
            cwd=config.ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )  # fmt: skip
    threading.Thread(target=proc.wait, daemon=True).start()
    return run


def ask_to_stop() -> None:
    """The run ends after the video it is on."""
    run = record()
    if run and run["state"] in RUNNING:
        stop_file().touch()


def why_stop(refused: int) -> str | None:
    if stop_file().exists():
        return "you stopped it"
    if refused >= REFUSALS:
        return f"YouTube refused {refused} downloads in a row"
    if auto.stopped_by():
        return "a person found a wrong name"
    return None


def one(video_id: str) -> dict:
    """Prepare one video in a process of its own, and wait for it. The speech models
    and the audio stay in that process and go when it ends: in this one, they piled
    up from video to video, to 16 GB after a few hours."""
    subprocess.run(
        [sys.executable, "-m", "ingest.interviews", "run", video_id],
        cwd=config.ROOT,
        check=False,
    )
    job = jobs.read_job(video_id)
    if job is None:
        raise RuntimeError(f"the job of {video_id} is gone")
    return jobs.refresh(job)  # one that died is marked failed


def run(members: dict[str, int], count: int, *, begun: bool = False) -> list[dict]:
    """Prepare the next `count` waiting videos in this process."""
    state = (record() if begun else None) or begin(count)
    state = save({**state, "state": "running", "pid": os.getpid()})
    os.nice(10)
    prepared: list[dict] = []
    refused, reason = 0, None
    try:
        videos = archive.harvested()
        waiting = archive.waiting(videos, archive.review_states(videos), members)
        for video in waiting[:count]:
            reason = why_stop(refused)
            if reason:
                break
            vid = video["video_id"]
            if jobs.read_job(vid):  # started by someone since
                continue
            state = save({**state, "current": vid})
            archive.prepare(video, members, launch_worker=False)
            job = one(vid)
            prepared.append(job)
            failed = job["state"] == "failed"
            refused = refused + 1 if failed and "DownloadError" in job["error"] else 0
            state = save({**state, "done": [*state["done"], vid], "current": None})
    except BaseException as exc:
        reason = f"it failed: {type(exc).__name__}: {exc}"
        raise
    finally:
        save({**state, "state": "stopped" if reason else "finished", "reason": reason,
              "current": None, "pid": None, "finished_at": jobs.now()})  # fmt: skip
        stop_file().unlink(missing_ok=True)
    return prepared
