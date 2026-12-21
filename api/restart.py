"""Restarting the local server from the operator's page, to take in new code and .env.

The process replaces itself with the command it was started with, so it keeps its
terminal and Ctrl-C still ends it. uvicorn first finishes the requests it has, and
api.app's shutdown then calls `again`. Bulk naming, interviews being prepared and
a publish run in processes of their own and are not touched.
"""

import os
import signal
import subprocess
import sys
from uuid import uuid4

from ingest import config

# Another value after a restart: how the page knows the new server answers.
STARTED = uuid4().hex

_asked = False


def check() -> None:
    """Refuse when the server could not start again: the old one keeps running."""
    if not any("uvicorn" in part for part in sys.orig_argv):
        raise ValueError("this server was not started with uvicorn; restart it by hand")
    try:
        tried = subprocess.run(
            [sys.executable, "-c", "import api.app"],
            cwd=config.ROOT,
            env=config.SHELL_ENV,
            capture_output=True,
            text=True,
            timeout=90,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("not restarted: the code took too long to load") from exc
    if tried.returncode:
        why = (tried.stderr.strip().splitlines() or ["no message"])[-1]
        raise ValueError(f"not restarted, the code does not load: {why}")


def stop() -> None:
    """End this server the ordinary way, to be started again by `again`."""
    global _asked
    _asked = True
    os.kill(os.getpid(), signal.SIGTERM)


def again() -> None:
    """The last step of a shutdown: start anew if that was asked for."""
    if not _asked:
        return
    sys.stdout.flush()
    sys.stderr.flush()
    # Without what .env had set, or a value changed there would not be read.
    os.execve(
        sys.executable, [sys.executable, *sys.orig_argv[1:]], dict(config.SHELL_ENV)
    )
