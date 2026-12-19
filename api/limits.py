"""Limits for a public deployment, checked before a turn starts, so a refused
request gets a status code and nothing is spent:

- questions per IP address per hour, and new conversations per IP address per
  hour (in memory, never stored: the database keeps no IP address);
- turns per conversation;
- one turn at a time in a conversation, so each turn reads the one before;
- a daily ceiling on the model cost that the turns report.

How many questions need no account is in api/accounts.py.

Each refusal's `detail` is a code the web app words in its own language. The
counters live in this process, so the API runs as one process (one uvicorn
worker); a restart forgets them, which errs towards letting people ask.

Set by environment variables; 0 turns a limit off.
"""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque
from uuid import UUID

from fastapi import HTTPException

QUESTIONS_PER_HOUR = int(os.getenv("QUESTIONS_PER_HOUR", "30"))
CONVERSATIONS_PER_HOUR = int(os.getenv("CONVERSATIONS_PER_HOUR", "30"))
TURNS_PER_CONVERSATION = int(os.getenv("TURNS_PER_CONVERSATION", "40"))
DAILY_COST_USD = float(os.getenv("DAILY_COST_USD", "2.0"))

HOUR = 3600.0


class Window:
    """At most `limit` events per key in the last `span` seconds."""

    def __init__(self, limit: int, clock=time.monotonic, span: float = HOUR):
        self.limit = limit
        self.span = span
        self.clock = clock
        self.seen: dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def take(self, key: str) -> int | None:
        """Count one more event for `key`; None if allowed, else the seconds
        until the oldest event in the window leaves it."""
        if self.limit <= 0:
            return None
        now = self.clock()
        with self.lock:
            times = self.seen[key]
            while times and now - times[0] >= self.span:
                times.popleft()
            if len(times) >= self.limit:
                return max(1, int(self.span - (now - times[0])) + 1)
            times.append(now)
            if len(self.seen) > 100_000:  # forget idle addresses
                for idle in [k for k, v in self.seen.items() if not v]:
                    del self.seen[idle]
            return None


questions = Window(QUESTIONS_PER_HOUR)
conversations = Window(CONVERSATIONS_PER_HOUR)

_running: set[UUID] = set()
_running_lock = threading.Lock()


def refuse(status: int, code: str, retry_after: int | None = None):
    headers = {"Retry-After": str(retry_after)} if retry_after else None
    raise HTTPException(status, code, headers=headers)


def per_address(window: Window, address: str) -> None:
    wait = window.take(address)
    if wait is not None:
        refuse(429, "too_many_questions", wait)


def per_conversation(turns_so_far: int) -> None:
    if TURNS_PER_CONVERSATION > 0 and turns_so_far >= TURNS_PER_CONVERSATION:
        refuse(429, "conversation_full")


def spent_today(conn) -> float:
    """The model cost of the turns of the last 24 hours, as they reported it."""
    row = conn.execute(
        "SELECT coalesce(sum((usage->>'cost_usd')::numeric), 0) "
        "FROM conversation_turns WHERE asked_at > now() - interval '24 hours'"
    ).fetchone()
    return float(row[0])


def daily_cost(conn) -> None:
    if DAILY_COST_USD > 0 and spent_today(conn) >= DAILY_COST_USD:
        refuse(503, "daily_limit", 3600)


def claim(conversation_id: UUID) -> None:
    """Mark a conversation as answering; refused if it already is."""
    with _running_lock:
        if conversation_id in _running:
            refuse(409, "busy")
        _running.add(conversation_id)


def release(conversation_id: UUID) -> None:
    with _running_lock:
        _running.discard(conversation_id)
