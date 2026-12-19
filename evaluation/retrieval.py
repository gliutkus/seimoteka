"""Retrieval check: does search put the passage a question was written from on top?

    uv run python -m evaluation.retrieval     # writes reports/retrieval.md

Two sets of questions. The document questions of the evaluation set (questions.json)
were written by hand, each with a paraphrase that avoids its passage's words, and are
searched with the filters a correct tool call would pass. The questions of passages.json
were written by a model from passages drawn at random (evaluation/passages.py); they are
searched with the kind of document and, for speech, the speaker, but no bill number or
date, which a voter would not know. They are the harder set and the larger one.

A passage counts as found at the first hit whose text contains it; matching on text and
not on chunk id survives reloads, and lets two versions of a bill with the same article
both count. BM25 always runs; dense and hybrid join once the chunks carry vectors. The
`+ rewrites` modes need a key: the chat model rewrites each question as the agent's
searches are rewritten (rag.query.rewrite), every phrasing is searched, and the rankings
are fused.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

import psycopg

from ingest.config import (
    DATABASE_URL,
    EMBEDDING_DIM,
    EMBEDDING_MODEL,
    OPENROUTER_API_KEY,
    ROOT,
)
from ingest.names import normal
from rag import agent as bot
from rag import embed, prompts, toolkit
from rag import query as translation

QUESTIONS = Path(__file__).with_name("questions.json")
PASSAGES = Path(__file__).with_name("passages.json")
REPORT = ROOT / "reports" / "retrieval.md"
K = 10
AT_ONCE = 4  # questions: each search takes memory in the database
SETS = {
    "question": "written by hand",
    "paraphrase": "the same, paraphrased",
    "passages": "from random passages",
}


def found_at(item: dict, hits: list[dict]) -> int | None:
    """Rank of the first hit that contains the item's passage."""
    passage = normal(item["passage"])
    for rank, hit in enumerate(hits, 1):
        if passage in normal(hit["content"]):
            return rank
    return None


def filters(conn, spec: dict) -> dict:
    one = toolkit.one_mp
    return {
        "types": spec.get("types") or toolkit.SEARCHED_BY_DEFAULT,
        "speaker": one(conn, spec["speaker"])[0] if "speaker" in spec else None,
        "subject": one(conn, spec["subject"])[0] if "subject" in spec else None,
        "since": date.fromisoformat(spec["since"]) if "since" in spec else None,
        "until": date.fromisoformat(spec["until"]) if "until" in spec else None,
        "bill": spec.get("bill"),
    }


def modes(conn) -> list[str]:
    """BM25 always; dense and hybrid once the chunks carry vectors from the
    configured model and questions can be embedded; rewriting with a key."""
    configured = f"{EMBEDDING_MODEL}@{EMBEDDING_DIM}"
    vectors = (
        bool(OPENROUTER_API_KEY)
        and embed.stored_model(conn) == configured
        and conn.execute(
            "SELECT 1 FROM chunks WHERE embedding IS NOT NULL LIMIT 1"
        ).fetchone()
        is not None
    )
    available = ["bm25", "dense", "hybrid"] if vectors else ["bm25"]
    if OPENROUTER_API_KEY:
        available.append("bm25 + rewrites")
    if vectors:
        available.append("hybrid + rewrites")
    return available


def ranks_of(item: dict, variant: str, available: list[str], rewriter) -> dict:
    """The passage's rank in every mode, and the rewrites, for one question."""
    text = item.get(variant) or item["question"]
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        params = filters(conn, item["retrieval"])
        rewrites = []
        if rewriter is not None:
            rewrites, _ = translation.rewrite(rewriter, text, params["types"], conn)
        phrasings = [text, *rewrites]
        vectors = toolkit.query_vectors(conn, phrasings)
        ranks = {}
        for mode in available:
            base, _, rewritten = mode.partition(" + ")
            n = len(phrasings) if rewritten else 1
            queries = [""] * n if base == "dense" else phrasings[:n]
            vecs = None if base == "bm25" else vectors[:n]
            hits = translation.fused_search(conn, queries, vecs, k=K, **params)
            ranks[mode] = found_at(item, hits)
    return {"ranks": ranks, "rewrites": rewrites, "text": text}


def summary(ranks: dict[str, int | None]) -> dict[str, float]:
    n = len(ranks)
    return {
        "hit@1": sum(1 for r in ranks.values() if r == 1) / n,
        "hit@5": sum(1 for r in ranks.values() if r and r <= 5) / n,
        "hit@10": sum(1 for r in ranks.values() if r) / n,
        "mrr": sum(1 / r for r in ranks.values() if r) / n,
    }


def write_report(asked: dict[str, dict[str, dict]], available: list[str]) -> None:
    sizes = ", ".join(f"{len(found)} {SETS[name]}" for name, found in asked.items())
    lines = [
        "# Retrieval check",
        "",
        f"Generated {datetime.now():%Y-%m-%d %H:%M} by `uv run python -m "
        f"evaluation.retrieval` with prompts {prompts.VERSION}. Regenerate; do "
        "not edit.",
        "",
        f"Questions: {sizes}. Top {K} hits. Each question was written from one "
        "passage, and a search succeeds when that passage comes back. In the "
        "`+ rewrites` modes the chat model also rewrites each question into the "
        "record's words, and the rankings of every phrasing are fused.",
        "",
        "| questions | mode | hit@1 | hit@5 | hit@10 | MRR |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for name, found in asked.items():
        for mode in available:
            s = summary({key: one["ranks"][mode] for key, one in found.items()})
            lines.append(
                f"| {SETS[name]} | {mode} | {s['hit@1']:.2f} | {s['hit@5']:.2f} "
                f"| {s['hit@10']:.2f} | {s['mrr']:.2f} |"
            )
    for name, found in asked.items():
        lines += [
            "",
            f"## Questions {SETS[name]}",
            "",
            f"| question | {' | '.join(available)} |",
            "| --- |" + " --- |" * len(available),
        ]
        for key, one in found.items():
            cells = " | ".join(str(one["ranks"][mode] or "-") for mode in available)
            lines.append(f"| {key} | {cells} |")
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text("\n".join(lines) + "\n", "utf-8")


def main() -> None:
    items = json.loads(QUESTIONS.read_text("utf-8"))["items"]
    items = [item for item in items if "retrieval" in item]
    drawn = json.loads(PASSAGES.read_text("utf-8"))["items"]
    sets = {"question": items, "paraphrase": items, "passages": drawn}
    rewriter = bot.build_model() if OPENROUTER_API_KEY else None
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        available = modes(conn)
    embed.warmup_local()
    asked = {}
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for name, questions in sets.items():
            found = pool.map(
                lambda item, v=name: ranks_of(item, v, available, rewriter), questions
            )
            asked[name] = {
                item["id"]: one for item, one in zip(questions, found, strict=True)
            }
    write_report(asked, available)
    for name, found in asked.items():
        for mode in available:
            ranks = {key: one["ranks"][mode] for key, one in found.items()}
            print(SETS[name], mode, summary(ranks))
    print(f"written {REPORT}")


if __name__ == "__main__":
    main()
