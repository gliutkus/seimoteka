"""Query translation: routing, decomposition, and rewriting into the record's words.

People ask in everyday words, and the record answers in parliamentary ones: a
speech about fuel prices speaks of "akcizo tarifai degalams", a finding of
"viešųjų ir privačių interesų derinimas". Two structured model calls bridge the
gap, and the app shows what each produced.

`plan`, once per question and before the agent, routes and decomposes. The route
is `votes` when only the roll-call tools can answer, `documents` when only the
document search can, `both` when the question needs each, and `unsure` when it is
none of these clearly. The agent is offered the routed tools only; under `both`
it must use a tool of each kind before it answers, and `unsure` offers every
tool. A question that asks several things is split into sub-questions, which the
agent is told to answer one by one.

`rewrite`, once per document search, writes up to three reformulations in the
vocabulary of the documents searched, and `fused_search` searches the query and
each reformulation under the same filters and merges their rankings by
reciprocal rank fusion: a passage several phrasings find rises, and one that only
a reformulation finds still counts. A reformulation may not bring in a person.
People are filtered on, never searched as text, so one that names an MP the
query does not name is dropped.

`rewrite_titles` does the same for a vote search whose topic no vote's title
contains word for word, in the words bills and laws are titled with: a question
about the second pension pillar becomes "Pensijų kaupimo įstatymo".
"""

from __future__ import annotations

from typing import Literal

from langchain.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from ingest.names import normal

from . import prompts, retrieval
from .people import find_mps

MAX_PARTS = 4
MAX_REWRITES = 3
REWRITE_CHARS = 300
PER_QUERY = 20  # hits each phrasing contributes to the fusion
HISTORY_CHARS = 500  # of each earlier message shown to the planner
DOCUMENT_KINDS = {
    "stenogram": "sitting stenograms (speeches in the chamber)",
    "programme": "the parties' 2024 election programmes",
    "ethics": "findings of the Seimas Ethics and Procedures Commission",
    "vtek": "decisions of the Chief Official Ethics Commission (VTEK)",
    "bill": "texts of bills",
    "explanatory_note": "explanatory notes of bills (why a bill is proposed)",
    "youtube_interview": "transcripts of interviews and talk shows (spoken language)",
}


class Plan(BaseModel):
    """What a question about the Seimas record needs, and the parts it asks."""

    route: Literal["votes", "documents", "both", "unsure"] = Field(
        description=(
            "votes: only the roll-call record is needed (how an MP or fraction "
            "voted, how a vote went, how often two MPs voted alike, how united a "
            "fraction was, how a party's MPs voted on a subject). documents: only "
            "a search of the documents is needed (what was said in the chamber, "
            "what a party promised, what an ethics finding or VTEK decision says, "
            "what a bill says). both: the question needs each. unsure: neither "
            "clearly."
        )
    )
    parts: list[str] = Field(
        description=(
            "The question as self-contained sub-questions in the question's own "
            "language, one for each thing it asks; a question asking one thing "
            "is one part."
        )
    )


class Rewrites(BaseModel):
    """Reformulations of a search query in the vocabulary of the record."""

    queries: list[str] = Field(
        description="Up to three alternative search queries in Lithuanian."
    )


def usage_of(message) -> dict:
    """Tokens and cost of one model call, as the turn's usage counts them."""
    counted = getattr(message, "usage_metadata", None) or {}
    metadata = getattr(message, "response_metadata", None) or {}
    return {
        "model_calls": 1,
        "input_tokens": counted.get("input_tokens", 0),
        "output_tokens": counted.get("output_tokens", 0),
        "cost_usd": float(metadata.get("cost") or 0),
    }


def structured(
    model, schema, messages, method: str = "function_calling"
) -> tuple[BaseModel | None, dict]:
    result = model.with_structured_output(
        schema, method=method, include_raw=True
    ).invoke(messages)
    return result["parsed"], usage_of(result["raw"])


def plan(
    model, question: str, history: list[dict] | None = None, earlier: str = ""
) -> tuple[Plan, dict]:
    """The route and parts of `question`, and the usage of the call, given the
    last two earlier messages and what earlier turns resolved (rag.memory.note).
    A reply that does not parse is `unsure`, with the question as its only part."""
    shown = "\n".join(
        f"{m['role']}: {m['content'][:HISTORY_CHARS]}" for m in (history or [])[-2:]
    )
    text = f"Question: {question}"
    if shown:
        text = f"Earlier in the conversation:\n{shown}\n\n{text}"
    if earlier:
        text = f"{text}\n\n{earlier}"
    parsed, usage = structured(
        model, Plan, [SystemMessage(prompts.PLAN), HumanMessage(text)]
    )
    if parsed is None:
        return Plan(route="unsure", parts=[question]), usage
    parts = [" ".join(p.split()) for p in parsed.parts if p.strip()][:MAX_PARTS]
    return Plan(route=parsed.route, parts=parts or [question]), usage


def rewrite(
    model, text: str, types: list[str] | None = None, conn=None
) -> tuple[list[str], dict]:
    """Up to MAX_REWRITES reformulations of a search, and the usage of the call."""
    kinds = ", ".join(
        DOCUMENT_KINDS[t] for t in (types or DOCUMENT_KINDS) if t in DOCUMENT_KINDS
    )
    parsed, usage = structured(
        model,
        Rewrites,
        [SystemMessage(prompts.rewrite(kinds)), HumanMessage(text)],
    )
    return kept(text, parsed.queries if parsed else [], conn), usage


def rewrite_titles(model, topic: str, conn=None) -> tuple[list[str], dict]:
    """Up to MAX_REWRITES rewrites of a vote search's subject in the words votes
    are titled with, for when no vote's title has every word of it as given."""
    parsed, usage = structured(
        model, Rewrites, [SystemMessage(prompts.TITLES), HumanMessage(topic)]
    )
    return kept(topic, parsed.queries if parsed else [], conn), usage


def kept(text: str, candidates: list[str], conn=None) -> list[str]:
    """Distinct, non-empty reformulations that differ from the query, cut to
    length; with `conn`, none that names an MP the query does not, and none that
    gives an MP an initial that is not theirs."""
    seen = {normal(text)}
    named = {c.id for c in find_mps(conn, text)} if conn is not None else set()
    out = []
    for candidate in candidates:
        query = " ".join(candidate.split())[:REWRITE_CHARS]
        key = normal(query)
        if not key or key in seen:
            continue
        if conn is not None:
            mps = find_mps(conn, query)
            if {mp.id for mp in mps} - named:
                continue  # it brings in a person
            if any(miscalled(conn, query, mp) for mp in mps):
                continue  # it misnames one
        seen.add(key)
        out.append(query)
    return out[:MAX_REWRITES]


def miscalled(conn, text: str, mp) -> bool:
    """Whether the text puts an initial before the MP's surname that is not the
    initial of their given name: a rewrite once wrote "R. Gedvilienė" for Aistė
    Gedvilienė. An initial is a capital and a period, so "į Gedvilą" is none."""
    given = mp.full_name.rsplit(" ", 1)[0]
    initials = {part[0] for part in normal(given).split()}
    words = text.split()
    for mark, word in zip(words, words[1:], strict=False):
        is_initial = len(mark) == 2 and mark[0].isupper() and mark[1] == "."
        if is_initial and normal(mark[0]) not in initials:
            if mp.id in {c.id for c in find_mps(conn, word)}:
                return True
    return False


def fused_search(
    conn,
    queries: list[str],
    vectors: list[list[float]] | None = None,
    *,
    k: int = 8,
    **filters,
) -> list[dict]:
    """The k best chunks over every phrasing: each phrasing is searched under the
    same filters, and their rankings are fused by reciprocal rank fusion.

    `found_by` lists the phrasings that ranked a chunk, 0 being the query as
    given; the BM25 and vector ranks shown are that query's own, so a chunk only
    a reformulation found has neither."""
    scores: dict[int, float] = {}
    hits: dict[int, dict] = {}
    if queries:
        retrieval.ensure_stats(conn)
    for i, text in enumerate(queries):
        vector = vectors[i] if vectors else None
        found = retrieval.search(
            conn,
            text,
            vector=vector,
            k=max(k, PER_QUERY),
            check_stats=False,
            **filters,
        )
        for rank, hit in enumerate(found, 1):
            if i > 0 and not hit.get("score"):
                continue  # never let unranked browse fallbacks enter RRF as rank 1
            chunk = hit["chunk_id"]
            scores[chunk] = scores.get(chunk, 0.0) + 1 / (retrieval.RRF_K + rank)
            if chunk not in hits:
                hits[chunk] = {**hit, "found_by": [], "dense_used": vector is not None}
                if i > 0:
                    hits[chunk]["lexical_rank"] = hits[chunk]["dense_rank"] = None
            elif vector is not None:
                hits[chunk]["dense_used"] = True
            hits[chunk]["found_by"].append(i)
    best = sorted(scores, key=lambda chunk: (-scores[chunk], chunk))[:k]
    return [{**hits[chunk], "score": round(scores[chunk], 5)} for chunk in best]
