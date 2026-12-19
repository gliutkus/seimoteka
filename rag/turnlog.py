"""Each turn, recorded in query_log: how it ended, what it used and where its time went.

Every turn is recorded, also one that failed: those are the ones to look into.
"""

from __future__ import annotations

from psycopg.types.json import Jsonb

from .toolkit import as_json
from .trace import ERROR_CHARS

LOG_SQL = """
    INSERT INTO query_log (question, translated, retrieval_mode, chunk_ids,
        tools_called, prompt_tokens, completion_tokens, cost_usd, latency_ms,
        status, error, steps)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
"""


# How a turn ended, by the event that says so.
ENDED = {
    "guard": "refused",
    "clarify": "clarified",
    "ungrounded": "withheld",
    "validation_error": "withheld",
    "over_budget": "withheld",
}


def status(events: list[dict], error: str | None = None) -> str:
    """answered, refused (a screen), clarified (which MP is meant), withheld (the
    answer failed a check) or failed (no answer: the provider, the database)."""
    if error:
        return "failed"
    return next((ENDED[e["type"]] for e in events if e["type"] in ENDED), "answered")


def translated(events: list[dict]) -> str | None:
    """What query translation made of a turn, as JSON: the route, the parts and
    each search's rewrites. None for a turn that was not planned."""
    plan = next((e for e in events if e["type"] == "plan"), None)
    if plan is None:
        return None
    rewrites = [
        rewrite
        for e in events
        if e["type"] == "tool_result" and isinstance(e["artifact"], dict)
        for rewrite in e["artifact"].get("queries", [])[1:]
    ]
    return as_json(
        {"route": plan["route"], "parts": plan["parts"], "rewrites": rewrites}
    )


def log_turn(
    conn,
    question: str,
    events: list[dict],
    usage: dict,
    ms: int,
    *,
    error: str | None = None,
    steps: list[dict] | None = None,
) -> None:
    """Record a turn in query_log: the question, what query translation made of it,
    the tools and passages it used, tokens, cost and latency, how it ended, and its
    `steps` (rag.trace)."""
    passages = [
        passage
        for event in events
        if event["type"] == "tool_result"
        for passage in (event["artifact"] or {}).get("passages", [])
    ]
    mode = None
    if passages:
        dense = any(
            p.get("dense_rank") is not None or p.get("dense_used") for p in passages
        )
        mode = "hybrid" if dense else "bm25"
    conn.execute(
        LOG_SQL,
        (
            question,
            translated(events),
            mode,
            [p["chunk_id"] for p in passages],
            [
                e["name"] if e["type"] == "tool_call" else f"guard:{e['reason']}"
                for e in events
                if e["type"] in ("tool_call", "guard")
            ],
            usage.get("input_tokens"),
            usage.get("output_tokens"),
            usage.get("cost_usd"),
            ms,
            status(events, error),
            error[:ERROR_CHARS] if error else None,
            Jsonb(steps or []),
        ),
    )
