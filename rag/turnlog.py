"""Each answered turn, recorded in query_log."""

from __future__ import annotations

from .toolkit import as_json

LOG_SQL = """
    INSERT INTO query_log (question, translated, retrieval_mode, chunk_ids,
        tools_called, prompt_tokens, completion_tokens, cost_usd, latency_ms)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
"""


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


def log_turn(conn, question: str, events: list[dict], usage: dict, ms: int) -> None:
    """Record a turn in query_log: the question, what query translation made of it,
    the tools and passages it used, tokens, cost and latency."""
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
        ),
    )
