"""A conversation as both interfaces keep it: a list of turns, each a dict with
"question", "answer", "events" (as rag.agent.turn yields them, previews left
out), "usage" and "error". What the model may read of earlier turns, the
sources a turn found, and the conversation as a download are worked out here, so
the downloads and the API agree."""

from __future__ import annotations

import json

from . import memory

DOC_TYPES = {
    "stenogram": "Posėdžio stenograma",
    "programme": "Rinkimų programa",
    "vtek": "VTEK sprendimas",
    "ethics": "Etikos ir procedūrų komisijos išvada",
    "bill": "Teisės akto projektas",
    "explanatory_note": "Aiškinamasis raštas",
    "youtube_interview": "YouTube interviu",
}


def answered(turns: list[dict]) -> list[dict]:
    """Earlier turns the model may read. A turn that failed is left out, and so is
    one a screen refused: its question would reach the model after all."""
    return [
        turn
        for turn in turns
        if turn["answer"]
        and not turn.get("error")
        and not any(e["type"] == "guard" for e in turn.get("events", []))
    ]


def history(turns: list[dict]) -> list[dict]:
    """Earlier turns, as the model reads them."""
    messages = []
    for turn in answered(turns):
        messages.append({"role": "user", "content": turn["question"]})
        messages.append({"role": "assistant", "content": turn["answer"]})
    return messages


def resolved(turns: list[dict]) -> dict[str, list[str]]:
    """What the tools of the turns the model may read resolved (rag.memory)."""
    return memory.resolved([turn["events"] for turn in answered(turns)])


def sources(events: list[dict]) -> dict[str, str]:
    """The votes and documents a turn's tools returned: url → label."""
    found: dict[str, str] = {}
    for event in events:
        if event["type"] != "tool_result":
            continue
        data = event["artifact"] or {}
        votes = data.get("votes", [])
        # fraction_cohesion reports "votes" as a count, not rows
        for vote in votes if isinstance(votes, list) else []:
            subject = vote["subject"] or "be pavadinimo"
            found.setdefault(
                vote["source"], f"Balsavimas {vote['voted_at']}: {subject}"
            )
        for p in data.get("passages", []):
            kind = DOC_TYPES.get(p["doc_type"], p["doc_type"])
            found.setdefault(p["source_url"], f"{kind}: {p['title']}")
    return found


def markdown_export(turns: list[dict]) -> str:
    parts = ["# Seimoteka\n"]
    for turn in turns:
        parts.append(f"## {turn['question']}\n\n{turn['error'] or turn['answer']}\n")
        found = sources(turn["events"])
        if found:
            links = "\n".join(f"- [{label}]({url})" for url, label in found.items())
            parts.append(f"Šaltiniai:\n\n{links}\n")
    return "\n".join(parts)


def json_export(turns: list[dict]) -> str:
    export = [
        {
            "question": turn["question"],
            "answer": turn["answer"],
            "error": turn["error"],
            "usage": turn["usage"],
            "sources": sources(turn["events"]),
        }
        for turn in turns
    ]
    return json.dumps(export, ensure_ascii=False, indent=2, default=str)
