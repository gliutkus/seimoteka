"""Delete what users typed after RETENTION_DAYS (default 90): turns asked before
then, conversations left with no turns, and query_log rows. A link to a deleted
answer then says there is no such answer. Page views, and counts of free
questions not touched since then, go too, and sessions and sign-in codes once they
have expired. Each finished day's totals are kept first (api/counters.py): numbers
only. Accounts stay until their owner deletes them.

    uv run python -m api.retention            # once
    uv run python -m api.retention --every 6  # every 6 hours, as compose runs it
"""

from __future__ import annotations

import argparse
import logging
import os
import time

import psycopg

from ingest.config import DATABASE_URL

from . import counters

log = logging.getLogger(__name__)
_raw_days = os.getenv("RETENTION_DAYS", "").strip()
RETENTION_DAYS = int(_raw_days) if _raw_days else 90

PURGE = (
    "DELETE FROM conversation_turns WHERE asked_at < now() - make_interval(days => %s)",
    "DELETE FROM conversations c WHERE created_at < now() - make_interval(days => %s) "
    "AND NOT EXISTS "
    "(SELECT 1 FROM conversation_turns t WHERE t.conversation_id = c.id)",
    "DELETE FROM query_log WHERE asked_at < now() - make_interval(days => %s)",
    "DELETE FROM visitors WHERE last_at < now() - make_interval(days => %s)",
    "DELETE FROM page_views WHERE viewed_at < now() - make_interval(days => %s)",
)
EXPIRED = (
    "DELETE FROM user_sessions WHERE expires_at < now()",
    "DELETE FROM login_codes WHERE expires_at < now()",
)


def purge(conn, days: int = RETENTION_DAYS) -> list[int]:
    """Rows deleted from conversation_turns, conversations, query_log, visitors
    and page_views, in one transaction, with the expired sessions and codes."""
    with conn.transaction():
        counters.roll_up(conn)
        for sql in EXPIRED:
            conn.execute(sql)
        return [conn.execute(sql, (days,)).rowcount for sql in PURGE]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--every", type=float, help="repeat every this many hours")
    args = parser.parse_args()
    if RETENTION_DAYS <= 0:
        raise SystemExit("RETENTION_DAYS must be at least 1.")
    if args.every is not None and args.every <= 0:
        raise SystemExit("--every must be positive.")
    while True:
        try:
            with psycopg.connect(DATABASE_URL) as conn:
                turns, conversations, logged, visitors, views = purge(conn)
            print(
                f"retention {RETENTION_DAYS} days: deleted {turns} turns, "
                f"{conversations} conversations, {logged} query_log rows, "
                f"{visitors} visitors, {views} page views",
                flush=True,
            )
        except psycopg.Error as exc:
            if not args.every:
                raise
            log.warning("retention pass failed (will retry): %s", exc)
        if not args.every:
            return
        time.sleep(args.every * 3600)


if __name__ == "__main__":
    main()
