"""Delete what users typed after RETENTION_DAYS (default 90): turns asked before
then, conversations left with no turns, and query_log rows. A link to a deleted
answer then says there is no such answer.

    uv run python -m api.retention            # once
    uv run python -m api.retention --every 6  # every 6 hours, as compose runs it
"""

from __future__ import annotations

import argparse
import os
import time

import psycopg

from ingest.config import DATABASE_URL

RETENTION_DAYS = int(os.getenv("RETENTION_DAYS", "90"))

PURGE = (
    "DELETE FROM conversation_turns WHERE asked_at < now() - make_interval(days => %s)",
    "DELETE FROM conversations c WHERE created_at < now() - make_interval(days => %s) "
    "AND NOT EXISTS "
    "(SELECT 1 FROM conversation_turns t WHERE t.conversation_id = c.id)",
    "DELETE FROM query_log WHERE asked_at < now() - make_interval(days => %s)",
)


def purge(conn, days: int = RETENTION_DAYS) -> list[int]:
    """Rows deleted from conversation_turns, conversations and query_log, in one
    transaction."""
    with conn.transaction():
        return [conn.execute(sql, (days,)).rowcount for sql in PURGE]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--every", type=float, help="repeat every this many hours")
    args = parser.parse_args()
    if RETENTION_DAYS <= 0:
        raise SystemExit("RETENTION_DAYS must be at least 1.")
    while True:
        with psycopg.connect(DATABASE_URL) as conn:
            turns, conversations, logged = purge(conn)
        print(
            f"retention {RETENTION_DAYS} days: deleted {turns} turns, "
            f"{conversations} conversations, {logged} query_log rows",
            flush=True,
        )
        if not args.every:
            return
        time.sleep(args.every * 3600)


if __name__ == "__main__":
    main()
