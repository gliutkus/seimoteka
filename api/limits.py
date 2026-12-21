"""Limits for a public deployment, checked before a turn starts, so a refused
request gets a status code and nothing is spent:

- questions per IP address per hour, and new conversations per IP address per
  hour (in memory, never stored: the database keeps no IP address);
- turns per conversation;
- one turn at a time in a conversation, so each turn reads the one before;
- a number of turns answered at the same time, in all conversations;
- a daily ceiling on the model cost that the turns report. A turn being answered
  has reported nothing yet, so an estimate is held for it until it ends.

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


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw and raw.strip() else default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return float(raw) if raw and raw.strip() else default


QUESTIONS_PER_HOUR = _env_int("QUESTIONS_PER_HOUR", 30)
CONVERSATIONS_PER_HOUR = _env_int("CONVERSATIONS_PER_HOUR", 30)
TURNS_PER_CONVERSATION = _env_int("TURNS_PER_CONVERSATION", 40)
CONCURRENT_TURNS = _env_int("CONCURRENT_TURNS", 24)
DAILY_COST_USD = _env_float("DAILY_COST_USD", 2.0)
# What a turn still being answered may cost: several times the dearest seen.
TURN_COST_USD = _env_float("TURN_COST_USD", 0.02)

HOUR = 3600.0
PRUNE_AFTER = 100_000
MAX_KEYS = 200_000
PRUNE_INTERVAL = 60.0


class Window:
    """At most `limit` events per key in the last `span` seconds."""

    def __init__(self, limit: int, clock=time.monotonic, span: float = HOUR):
        self.limit = limit
        self.span = span
        self.clock = clock
        self.seen: dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()
        self._last_prune = -PRUNE_INTERVAL

    def _prune(self, now: float) -> None:
        if len(self.seen) <= PRUNE_AFTER:
            return
        if now - self._last_prune < PRUNE_INTERVAL and len(self.seen) <= MAX_KEYS:
            return
        self._last_prune = now
        for idle in [
            k for k, v in self.seen.items() if not v or now - v[-1] >= self.span
        ]:
            del self.seen[idle]
        if len(self.seen) > MAX_KEYS:
            oldest = sorted(self.seen, key=lambda k: self.seen[k][-1])
            for key in oldest[: len(self.seen) - PRUNE_AFTER]:
                del self.seen[key]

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
            self._prune(now)
            return None

    def refund(self, key: str) -> None:
        """Undo the most recent counted event for `key` (e.g. a downstream refusal)."""
        if self.limit <= 0:
            return
        with self.lock:
            times = self.seen.get(key)
            if times:
                times.pop()
                if not times:
                    del self.seen[key]


questions = Window(QUESTIONS_PER_HOUR)
conversations = Window(CONVERSATIONS_PER_HOUR)

_running: set[UUID] = set()
_running_lock = threading.Lock()
_reserved: dict[UUID, float] = {}  # conversation -> held for its running turn
_reserved_lock = threading.Lock()


class Refused(HTTPException):
    """A limit's refusal. The app counts them by code (api/app.py)."""


def refuse(status: int, code: str, retry_after: int | None = None):
    headers = {"Retry-After": str(retry_after)} if retry_after else None
    raise Refused(status, code, headers=headers)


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
        "SELECT coalesce(sum(CASE WHEN (usage->>'cost_usd') ~ "
        "'^[0-9]+(\\.[0-9]+)?([eE][+-]?[0-9]+)?$' "
        "THEN (usage->>'cost_usd')::numeric ELSE 0 END), 0) "
        "FROM conversation_turns WHERE asked_at > now() - interval '24 hours'"
    ).fetchone()
    return float(row[0])


def daily_cost(conn, conversation_id: UUID) -> None:
    """Hold the estimated cost of this conversation's turn, or refuse it. One at a
    time, so questions asked at the same moment see each other. release() lets the
    money go, after the turn is saved with what it did cost."""
    if DAILY_COST_USD <= 0:
        return
    with _reserved_lock:
        if spent_today(conn) + sum(_reserved.values()) >= DAILY_COST_USD:
            refuse(503, "daily_limit", 3600)
        _reserved[conversation_id] = TURN_COST_USD


def claim(conversation_id: UUID) -> None:
    """Mark a conversation as answering; refused if it already is, or if as many
    as the server takes at once are."""
    with _running_lock:
        if conversation_id in _running:
            refuse(409, "busy")
        if 0 < CONCURRENT_TURNS <= len(_running):
            refuse(503, "too_busy", 15)
        _running.add(conversation_id)


def release(conversation_id: UUID) -> None:
    """The turn has ended, however it did."""
    with _reserved_lock:
        _reserved.pop(conversation_id, None)
    with _running_lock:
        _running.discard(conversation_id)
