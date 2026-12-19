"""What a turn keeps of the conversation before it.

The model reads earlier turns as text, and an answer's text is no record of what
it resolved: "jos" in a follow-up means the MP a tool resolved, by the roster's
name, not however the answer happened to spell her. So two things go forward:

- the earlier turns themselves, newest first, up to a token budget, dropping the
  oldest question and answer together;
- what the earlier turns' tools resolved, as a short note: MPs, fractions and
  parties by the names the tools returned, and the bill numbers and dates the
  tools were called with. It helps read a follow-up; it is not evidence, and
  nothing in it can be cited.
"""

from __future__ import annotations

from langchain_core.messages.utils import count_tokens_approximately

HISTORY_TOKENS = 6000  # of earlier turns shown to the model
KEPT = 3  # of each kind of resolved value, the most recent
# Where tool results name what they resolved, as the roster or list names it.
NAMED = {
    "mps": ("mp", "mp_a", "mp_b", "speaker", "subject"),
    "fractions": ("fraction",),
    "parties": ("party",),
}
LABELS = {
    "mps": "MPs",
    "fractions": "fractions",
    "parties": "parties",
    "bills": "bill numbers",
    "dates": "dates",
}
MARK = "Resolved earlier in this conversation"


def trimmed(history: list[dict], budget: int = HISTORY_TOKENS) -> list[dict]:
    """The most recent earlier messages within `budget` tokens, counted roughly,
    starting at a question: an answer is never shown without the question it
    answered."""
    kept: list[dict] = []
    used = 0
    for start in range(len(history) - 2, -2, -2):
        pair = history[max(start, 0) : start + 2]
        used += count_tokens_approximately(pair)
        if used > budget:
            break
        kept[:0] = pair
    while kept and kept[0].get("role") != "user":
        kept.pop(0)
    return kept


def resolved(turns: list[list[dict]]) -> dict[str, list[str]]:
    """What the successful tool calls of earlier turns resolved, oldest first,
    from each turn's events (rag.agent.run): names from the results, and bill
    numbers and dates from the calls, as the tools were given them."""
    found: dict[str, list[str]] = {kind: [] for kind in LABELS}

    def add(kind: str, value) -> None:
        if isinstance(value, str) and value.strip():
            if value in found[kind]:
                found[kind].remove(value)
            found[kind].append(value)

    for events in turns:
        pending: list[tuple[str, dict]] = []
        for event in events:
            kind = event["type"]
            if kind == "tool_call":
                pending.append((event["name"], event.get("args") or {}))
            elif kind == "tool_result":
                data = event.get("artifact") or {}
                for group, keys in NAMED.items():
                    for key in keys:
                        add(group, data.get(key))
                match = next(
                    (i for i, (n, _) in enumerate(pending) if n == event["name"]), None
                )
                if match is not None:
                    _, args = pending.pop(match)
                    add("bills", args.get("bill"))
                    since, until = args.get("since"), args.get("until")
                    if since or until:
                        add("dates", f"{since or '…'} – {until or '…'}")
            elif kind == "tool_error":
                match = next(
                    (i for i, (n, _) in enumerate(pending) if n == event["name"]), None
                )
                if match is not None:
                    pending.pop(match)
    return {kind: values[-KEPT:] for kind, values in found.items() if values}


def note(found: dict[str, list[str]]) -> str:
    """The resolved values as a few lines for the model, or "" when none."""
    if not found:
        return ""
    lines = [f"- {LABELS[kind]}: {'; '.join(values)}" for kind, values in found.items()]
    return (
        f"{MARK} (to read a follow-up by; not a source, cite nothing from it):\n"
        + "\n".join(lines)
    )
