"""What runs on the computer with the recordings, and the memory each part takes.

The operator's pages show it in a bar at the bottom. A job is a process this
project started, with everything it started in turn (downloads, ffmpeg, speech
models) counted with it. Postgres runs in Docker, whose own numbers are asked for.
Other programs are listed by name only, the largest first.
"""

import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import psutil

from ingest.interviews import bulk, jobs

# Kept between looks: a process's CPU share is measured since the last one.
_seen: dict[int, psutil.Process] = {}
_docker: tuple[float, list[dict]] = (0.0, [])
_docker_lock = threading.Lock()
DOCKER_SECONDS = 15
OTHERS = 6

_SIZE = re.compile(r"([\d.]+)\s*([KMGT]?i?B)", re.I)
_UNITS = {"b": 1, "kb": 1e3, "mb": 1e6, "gb": 1e9, "tb": 1e12,
          "kib": 2**10, "mib": 2**20, "gib": 2**30, "tib": 2**40}  # fmt: skip


class _Usage(ctypes.Structure):
    """rusage_info_v0 from macOS's <sys/resource.h>."""

    _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [
        (name, ctypes.c_uint64)
        for name in (
            "user",
            "system",
            "idle",
            "interrupts",
            "pageins",
            "wired",
            "resident",
            "footprint",
            "start",
            "exit",
        )  # fmt: skip
    ]


_libproc = ctypes.CDLL("/usr/lib/libproc.dylib") if sys.platform == "darwin" else None


def memory(pid: int, rss: int) -> int:
    """What a process holds. On macOS that is its footprint, as Activity Monitor
    shows it: RSS leaves out what was compressed or swapped, often most of it."""
    if _libproc is None:
        return rss
    usage = _Usage()
    if _libproc.proc_pid_rusage(pid, 0, ctypes.byref(usage)) != 0:
        return rss  # another user's process
    return usage.footprint


def _process(pid: int) -> psutil.Process:
    found = _seen.get(pid)
    if found is None or not found.is_running():
        found = _seen[pid] = psutil.Process(pid)
        found.cpu_percent(None)  # the first reading is always 0
    return found


def _ours(cmd: list[str]) -> bool:
    text = " ".join(cmd)
    return "python" in (cmd[0] if cmd else "").lower() and (
        "-m ingest." in text or "deploy/publish.py" in text
    )


def _title(video_id: str) -> str:
    job = jobs.read_job(video_id) or {}
    return job.get("title") or video_id


def _name(cmd: list[str]) -> tuple[str, str]:
    """What a job is, in words, and the video it works on, if any."""
    text = " ".join(cmd)
    if "deploy/publish.py" in text:
        return "Publishing to the website", ""
    if "ingest.youtube_new" in text:
        return "Finding new videos", ""
    if "ingest.interviews" in text:
        after = (
            cmd[cmd.index("ingest.interviews") + 1 :]
            if "ingest.interviews" in cmd
            else []
        )
        if after[:1] == ["prepare"]:
            now = (bulk.record() or {}).get("current")
            return (
                f"Bulk naming run, now: {_title(now)}" if now else "Bulk naming run"
            ), now or ""
        if after[:1] in (["run"], ["load"]) and len(after) > 1:
            verb = "Preparing" if after[0] == "run" else "Adding to the knowledge base"
            return f"{verb}: {_title(after[1])}", after[1]
    module = next((p for p in cmd if p.startswith("ingest.")), "a script")
    return f"Running {module}", ""


def _docker_stats() -> list[dict]:
    global _docker
    with _docker_lock:
        when, found = _docker
        if time.monotonic() - when < DOCKER_SECONDS or not shutil.which("docker"):
            return found
        found = []
        try:
            out = subprocess.run(
                ["docker", "stats", "--no-stream", "--format", "{{json .}}"],
                capture_output=True, text=True, timeout=10, check=True,
            ).stdout  # fmt: skip
            for line in out.splitlines():
                row = json.loads(line)
                used = _SIZE.match(row.get("MemUsage", ""))
                size = float(used[1]) * _UNITS[used[2].lower()] if used else 0
                found.append({
                    "name": f"Docker: {row.get('Name', '')}",
                    "memory": int(size),
                    "cpu": float(row.get("CPUPerc", "0").rstrip("%") or 0),
                })  # fmt: skip
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            found = []
        _docker = (time.monotonic(), found)
        return found


def look() -> dict:
    me = os.getpid()
    procs = {}
    for p in psutil.process_iter(["pid", "ppid", "name", "cmdline", "memory_info"]):
        info = p.info
        if info["memory_info"] is None:
            continue
        procs[info["pid"]] = info

    children: dict[int, list[int]] = {}
    for pid, info in procs.items():
        children.setdefault(info["ppid"], []).append(pid)

    # A job started by this server is a job of its own, not part of the server.
    def is_top(pid: int) -> bool:
        if pid == me:
            return True
        parent = procs.get(procs[pid]["ppid"]) or {}
        return _ours(procs[pid]["cmdline"] or []) and not _ours(
            parent.get("cmdline") or []
        )

    tops = [pid for pid in procs if is_top(pid)]

    def tree(pid: int) -> list[int]:
        found, todo = [], [pid]
        while todo:
            at = todo.pop()
            found.append(at)
            todo.extend(c for c in children.get(at, []) if not is_top(c))
        return found

    counted: set[int] = set()
    running = []
    for top in tops:
        members = [p for p in tree(top) if p in procs and p not in counted]
        counted.update(members)
        held, cpu, helpers = 0, 0.0, []
        for pid in members:
            held += memory(pid, procs[pid]["memory_info"].rss)
            try:
                cpu += _process(pid).cpu_percent(None)
            except psutil.Error:
                pass
            if pid != top:
                helpers.append(procs[pid]["name"])
        if top == me:
            name, video = "This server", ""
        else:
            name, video = _name(procs[top]["cmdline"] or [])
        try:
            started = _process(top).create_time()
        except psutil.Error:
            started = time.time()
        running.append({"name": name, "video_id": video or None, "pid": top,
                        "memory": held, "cpu": round(cpu, 1),
                        "seconds": int(time.time() - started),
                        "helpers": sorted(set(helpers))})  # fmt: skip
    for gone in set(_seen) - set(procs):
        _seen.pop(gone, None)

    others: dict[str, int] = {}
    for pid, info in procs.items():
        if pid in counted:
            continue
        app = (info["name"] or "?").split(" Helper")[0]
        others[app] = others.get(app, 0) + memory(pid, info["memory_info"].rss)
    machine = psutil.virtual_memory()
    return {
        "total": machine.total,
        "available": machine.available,
        "swap": psutil.swap_memory().used,
        "cpu": psutil.cpu_percent(None),
        "jobs": sorted(
            running, key=lambda r: (r["name"] != "This server", -r["memory"])
        ),
        "containers": _docker_stats(),
        "others": [
            {"name": n, "memory": m}
            for n, m in sorted(others.items(), key=lambda x: -x[1])[:OTHERS]
        ],  # fmt: skip
    }
