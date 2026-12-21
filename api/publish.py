"""Sending the local record to the public server from the operator's page.

The work is deploy/publish.py's, run in its own process so that it outlives the
page. Its output goes to a log, and the log says how it ended: the script prints
"Published." last and only when the server took the data. The server is
PUBLISH_TARGET in .env (user@server[:folder]); the page cannot choose another.
"""

import os
import re
import subprocess
import sys
import threading
from datetime import UTC, datetime

from ingest import config, youtube
from ingest.interviews import jobs

SCRIPT = [sys.executable, "-u", str(config.ROOT / "deploy" / "publish.py")]
TARGET = re.compile(r"local|[\w.-]+@[\w.-]+(:[\w./~-]+)?", re.ASCII)
DONE = "Published."


def target() -> str | None:
    value = os.environ.get("PUBLISH_TARGET", "").strip()
    if value and not TARGET.fullmatch(value):
        raise ValueError("PUBLISH_TARGET in .env must look like user@server:folder")
    return value or None


def state_file():
    return youtube.ROOT / "publish.json"


def log_file():
    return youtube.ROOT / "publish.log"


def lines() -> list[str]:
    if not log_file().exists():
        return []
    # rsync rewrites its progress line with carriage returns.
    text = log_file().read_text("utf-8", "replace")
    return [line.strip() for line in re.split(r"[\r\n]+", text) if line.strip()]


def current() -> dict | None:
    """The last publish: running, done or failed, with the last lines it wrote."""
    saved = youtube.read(state_file())
    if not saved:
        return None
    said = lines()
    if said and said[-1] == DONE:
        state = "done"
    elif jobs.alive(saved["pid"]):
        state = "running"
    else:
        state = "failed"
    finished = None
    if state != "running" and log_file().exists():
        finished = datetime.fromtimestamp(log_file().stat().st_mtime, UTC).isoformat(
            timespec="seconds"
        )
    return {
        "state": state,
        "started_at": saved["started_at"],
        "finished_at": finished,
        # What the server holds was read when the publish began.
        "published_at": saved["started_at"]
        if state == "done"
        else saved.get("published_at"),
        "lines": said[-1:] if state == "running" else said[-6:],
    }


def start() -> None:
    where = target()
    if where is None:
        raise ValueError("set PUBLISH_TARGET=user@server:folder in .env first")
    last = current()
    if last and last["state"] == "running":
        raise ValueError("publishing is already going on")
    # A loading interview's passages are written before they can be searched.
    if any(job["state"] == "loading" for job in jobs.all_jobs()):
        raise ValueError("an interview is being added right now; try in a minute")
    with log_file().open("w") as log:
        proc = subprocess.Popen(
            [*SCRIPT, where],
            cwd=config.ROOT,
            env={**os.environ, "PYTHONPATH": str(config.ROOT)},
            # Nobody can answer a password prompt here: SSH must use a key.
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    youtube.save(
        state_file(),
        {
            "pid": proc.pid,
            "started_at": jobs.now(),
            "published_at": (last or {}).get("published_at"),
        },
    )
    threading.Thread(target=proc.wait, daemon=True).start()
