"""Keep a server's record and homepage current, without a person.

    python -m ingest.daily           # once, now
    python -m ingest.daily --loop    # at 06:00, 13:00 and 20:00 in Vilnius

Run by the `update` service of deploy/compose.yml, in this order:

1. agendas, held and planned (ingest.agenda);
2. texts of the bills on them (ingest.bills.load_new);
3. votes, stenograms, search statistics and embeddings (ingest.update);
4. the homepage's and the parties' files, into SITE_DATA;
5. explanations of new votes, up to EXPLAIN_USD a day (rag.explain_batch.daily),
   and the homepage's files again.

A step that fails is reported and the others still run: what is loaded stays, with
its date. Agendas that did not answer are asked for again every hour, unless refused.
Interviews are not touched: recordings and voices stay on a local machine.

The local database can still be published here (deploy/publish.py). The mark this
module leaves in dataset_meta tells a publish to keep what the server collected, and
documents added here are numbered from FIRST_ID, so no two are given the same id.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import traceback
from datetime import datetime, timedelta

import psycopg

from . import agenda, bills, config, seimas, update
from .http import Blocked

HOURS = (6, 13, 20)
STATE = config.DATA_DIR / "seimas_daily.json"
MARK = "kept_current_here"  # read by deploy/publish.py
FIRST_ID = 1_000_000_000
PUBLISH_LOCK = "hashtext('seimoteka publish')"  # as in deploy/publish.py
AGENDAS_AGAIN = timedelta(hours=1)  # after an answer that did not come
AFTER_REFUSAL = timedelta(days=1)  # apps.lrs.lt is left alone for this long
EXPLAIN_USD = float(os.getenv("EXPLAIN_USD") or 1)
RETRY_AFTER = 60  # seconds
EXPORTS = ("export_brief.py", "export_parties.py")


def now() -> datetime:
    return datetime.now(seimas.VILNIUS)


def read_state() -> dict:
    try:
        return json.loads(STATE.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    part = STATE.with_name(f"{STATE.name}.part")
    part.write_text(json.dumps(state, ensure_ascii=False, indent=2), "utf-8")
    part.replace(STATE)


def last_slot(when: datetime) -> datetime:
    """The latest of HOURS that has passed."""
    for hour in reversed(HOURS):
        if when.hour >= hour:
            return when.replace(hour=hour, minute=0, second=0, microsecond=0)
    before = when - timedelta(days=1)
    return before.replace(hour=HOURS[-1], minute=0, second=0, microsecond=0)


def due(state: dict, when: datetime) -> bool:
    started = state.get("started_at")
    return not started or datetime.fromisoformat(started) < last_slot(when)


def mark(conn) -> None:
    conn.execute(seimas.META_SQL, (MARK, "yes"))
    for table in ("chunks", "documents"):
        conn.execute(
            f"SELECT setval('{table}_id_seq', {FIRST_ID}) FROM {table}_id_seq "
            f"WHERE last_value < {FIRST_ID}"
        )


def agendas(conn, state: dict) -> dict:
    refused = state.get("refused_at")
    if refused and now() - datetime.fromisoformat(refused) < AFTER_REFUSAL:
        return {"skipped": f"apps.lrs.lt refused at {refused}"}
    try:
        found = agenda.refresh(conn)
    except Blocked:
        state["refused_at"] = now().isoformat(timespec="seconds")
        raise
    state.pop("refused_at", None)
    return found


def record(conn) -> dict:
    job = update.run(conn=conn)
    if job["state"] != "done" and job.get("failed_step") == "votes_download":
        time.sleep(RETRY_AFTER)  # data.gov.lt sometimes does not answer in time
        job = update.run(conn=conn)
    if job["state"] != "done":
        problem = f"{job.get('failed_step')}: {job.get('error')}"
        update.run("embed", conn=conn)  # what the other steps loaded
        raise RuntimeError(problem)
    keys = ("portal", "stenograms", "embedding")
    return {key: job[key] for key in keys if key in job}


def export() -> dict:
    """In their own processes, which give their memory back."""
    for script in EXPORTS:
        subprocess.run(
            [sys.executable, f"web/{script}"],
            cwd=config.ROOT,
            env={**os.environ, "PYTHONPATH": str(config.ROOT)},
            check=True,
        )
    return {"files": len(EXPORTS)}


def explanations(conn) -> dict:
    from rag import explain_batch

    if not config.OPENROUTER_API_KEY or EXPLAIN_USD <= 0:
        return {"skipped": "no key or no budget"}
    # Held until this connection closes; also taken by rag.explain_batch itself.
    if not conn.execute(
        "SELECT pg_try_advisory_lock(hashtext('seimoteka.explain_batch'))"
    ).fetchone()[0]:
        return {"skipped": "another run is writing explanations"}
    return explain_batch.daily(conn, budget=EXPLAIN_USD)


def run() -> list[str]:
    """One update; the names of the steps that failed."""
    state = read_state()
    state |= {"started_at": now().isoformat(timespec="seconds"), "steps": {}}
    state.pop("agendas_tried_at", None)
    save_state(state)
    failed = []

    def step(name: str, work) -> None:
        began = time.monotonic()
        try:
            result = work()
        except (Exception, SystemExit) as exc:
            traceback.print_exc()
            failed.append(name)
            result = {"error": f"{type(exc).__name__}: {exc}"}
        result = {**result, "seconds": round(time.monotonic() - began)}
        state["steps"][name] = result
        save_state(state)
        print(json.dumps({name: result}, ensure_ascii=False), flush=True)

    with psycopg.connect(config.DATABASE_URL, autocommit=True) as conn:
        # A publish waits for this, and this for a publish. Not for the
        # explanations: they take long, and a publish does not undo them.
        conn.execute(f"SELECT pg_advisory_lock({PUBLISH_LOCK})")
        mark(conn)
        step("agendas", lambda: agendas(conn, state))
        step("bills", lambda: bills.load_new(conn))
        step("record", lambda: record(conn))
        conn.execute(f"SELECT pg_advisory_unlock({PUBLISH_LOCK})")
        step("site", export)
        step("explanations", lambda: explanations(conn))
        step("site", export)
    state["finished_at"] = now().isoformat(timespec="seconds")
    save_state(state)
    return failed


def agendas_due(state: dict, when: datetime) -> bool:
    """The last try failed an hour ago or more, and was not a refusal."""
    failed = "error" in state.get("steps", {}).get("agendas", {})
    tried = state.get("agendas_tried_at") or state.get("started_at")
    if not failed or not tried or state.get("refused_at"):
        return False
    return when - datetime.fromisoformat(tried) >= AGENDAS_AGAIN


def retry_agendas() -> None:
    """Only the agendas, and the homepage's files when they came."""
    state = read_state()
    state["agendas_tried_at"] = now().isoformat(timespec="seconds")
    save_state(state)
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as conn:
        conn.execute(f"SELECT pg_advisory_lock({PUBLISH_LOCK})")
        try:
            result = agendas(conn, state)
        except (Exception, SystemExit) as exc:
            traceback.print_exc()
            result = {"error": f"{type(exc).__name__}: {exc}"}
    state["steps"]["agendas"] = result
    save_state(state)
    print(json.dumps({"agendas": result}, ensure_ascii=False), flush=True)
    if "error" not in result:
        export()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--loop", action="store_true", help="run at each of HOURS")
    if not parser.parse_args().loop:
        if failed := run():
            raise SystemExit(f"failed: {', '.join(failed)}")
        return
    try:
        export()  # a new version may write the files differently
    except (OSError, subprocess.CalledProcessError):
        traceback.print_exc()
    while True:
        try:
            if due(read_state(), now()):
                run()
            elif agendas_due(read_state(), now()):
                retry_agendas()
        except (psycopg.Error, OSError, subprocess.CalledProcessError):
            traceback.print_exc()  # the database is away: a later round tries
        time.sleep(60)


if __name__ == "__main__":
    main()
