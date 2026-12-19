"""Plain-language explanations of votes: "Ką reiškia šis balsavimas?".

    uv run python -m rag.explain -60069 -60992     # write and store
    uv run python -m rag.explain -60069 --dry-run  # print, store nothing

An explanation is written once per vote and stored (vote_explanations), so the vote
page costs nothing to open. `gather` collects the only material the model may use:
the vote's own record, the bill's text in the version voted on, and what was said
about it in the chamber up to the vote. There is no tool use and no search by meaning,
so what was read is the same on every run and can be listed on the page.

The model writes claims, each in Lithuanian and English and each with a quotation
from its source. Then, before anything is stored:

- a quotation that is not in its source word for word is removed, and so is a claim
  left without one, or a claim with a number its sources do not contain;
- an argument is attributed by the source's own speaker field, never by the model;
- a second model reads each claim beside its sources and drops what they do not
  support.

The writer is told what was dropped and why, and may correct it; a correction
passes the same checks. Without a summary that passes, nothing is stored.

What is missing is stated by code (`gaps`), not by the model. The result and the
tally are the record's and are shown by the page; the model does not restate them.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from typing import Literal

import psycopg
from langchain.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openrouter import ChatOpenRouter
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from ingest.config import (
    CHAT_MODEL,
    DATABASE_URL,
    OPENROUTER_API_KEY,
)

from . import prompts
from .query import structured, usage_of

# Stronger than the writer, and from another company.
CHECK_MODEL = "anthropic/claude-sonnet-5.5"
# How replies are structured: Sonnet 5.5 refuses a forced tool call, and Luna
# sometimes returned one that did not parse.
SCHEMA = "json_schema"
BILL_CHARS = 40_000
DEBATE_CHARS = 60_000
BEFORE = 14  # passages before the result, where a vote has no bill
MIN_QUOTE = 15
CORRECTIONS = 3  # times the writer may correct what was dropped

VOTE_SQL = """
SELECT v.id, v.voted_at AT TIME ZONE 'Europe/Vilnius' AS voted_at,
       (v.voted_at AT TIME ZONE 'Europe/Vilnius')::date AS day,
       coalesce(v.question, al.title) AS question, v.formulation, v.kind,
       v.formulation_a, v.formulation_b, v.bill_number, ai.stage, v.result,
       v.total_for, v.total_against, v.total_abstain, v.page_url
FROM votes v
LEFT JOIN agenda_items ai ON ai.id = v.agenda_item_id
LEFT JOIN agenda_lines al ON al.id = v.agenda_line_id
WHERE v.id = %s AND v.has_individual_results
"""
BILL_SQL = """
SELECT c.bill_number, c.content, c.source_url, d.title, c.doc_date
FROM chunks c JOIN documents d ON d.id = c.document_id
WHERE c.doc_type = 'bill' AND c.bill_number = %s ORDER BY c.ordinal
"""
DAY_SQL = """
SELECT c.ordinal, c.doc_date, c.section, c.section_at AT TIME ZONE 'Europe/Vilnius'
           AS section_at, c.content, c.source_url, c.speaker_name, c.speaker_mp_id,
       c.fraction, d.title, d.metadata ? 'draft' AS draft, d.id AS document_id
FROM chunks c JOIN documents d ON d.id = c.document_id
WHERE c.doc_type = 'stenogram' AND c.doc_date = %s ORDER BY d.id, c.ordinal
"""
EARLIER_SQL = DAY_SQL.replace(
    "c.doc_date = %s", "c.doc_date < %s AND c.section LIKE %s"
).replace("ORDER BY d.id", "ORDER BY c.doc_date, d.id")


@dataclass
class Source:
    id: int
    kind: Literal["vote", "bill", "debate"]
    title: str
    date: str
    url: str
    text: str
    speaker: str | None = None
    mp_id: int | None = None
    fraction: str | None = None
    chair: bool = False
    choice: str | None = None  # how the speaker voted in this vote


class Quote(BaseModel):
    source: int = Field(description="The number of the source quoted.")
    text: str = Field(
        description="One continuous passage copied from that source letter for "
        "letter, in Lithuanian, at most 30 words."
    )


class Claim(BaseModel):
    """One or two plain sentences saying one thing the sources support."""

    lt: str = Field(description="In plain Lithuanian.")
    en: str = Field(description="The same, in plain English.")
    quotes: list[Quote] = Field(description="What supports it; at least one.")


class Explanation(BaseModel):
    """What a vote in the Seimas was about, for a reader new to parliament."""

    summary: Claim | None = Field(
        description="One sentence: what was being decided, concretely, and how it "
        "ended. No tally."
    )
    proposal: list[Claim] = Field(
        description="What was proposed, who proposed it, and the problem they named."
    )
    effect: list[Claim] = Field(
        description="What would change in practice, and for whom."
    )
    voting_for: Claim | None = Field(
        description="What a vote for (or for option A) meant in this very vote."
    )
    voting_against: Claim | None = Field(
        description="What a vote against (or for option B) meant in this very vote."
    )
    next: list[Claim] = Field(
        description="What the sources say happens next or still needs deciding."
    )
    supporters: list[Claim] = Field(
        description="Reasons speakers gave for the proposal, one speaker in each."
    )
    critics: list[Claim] = Field(
        description="Costs, objections and risks speakers raised, one speaker in each."
    )


class Verdict(BaseModel):
    claim: int
    reason: str = Field(description="What, if anything, the sources do not support.")
    supported: bool = Field(description="The decision that follows from the reason.")


class Verdicts(BaseModel):
    """Whether the sources beside each claim support all of it."""

    verdicts: list[Verdict]


# ----------------------------------------------------------------- material


def plain(text: str) -> str:
    """Text for comparing a quotation with its source: case, spacing, quotation
    marks and dashes do not count."""
    text = re.sub(r"[„“”\"'‘’]", "", text.replace("\xad", "")).replace("–", "-")
    return " ".join(text.casefold().split())


def announces(text: str, vote: dict) -> bool:
    """Whether the chair reads out this vote's tally in the passage."""
    count = vote["total_for"]
    return bool(
        re.search(rf"už\s*[–-]\s*{count}\b|\b{count}\s*[–-]\s*už\b", text, re.I)
        or (
            vote["kind"] == "alternative"
            and re.search(rf"\b{count}\b", text)
            and re.search(rf"\b{vote['total_against']}\b", text)
        )
    )


def _dict_rows(conn, sql: str, params=()) -> list[dict]:
    if hasattr(conn, "cursor"):
        return conn.cursor(row_factory=dict_row).execute(sql, params).fetchall()
    return conn.execute(sql, params).fetchall()


def debate(conn, vote: dict) -> tuple[list[dict], bool]:
    """What was said about the vote's subject up to its result, and whether the
    passage with the result was found."""
    day = _dict_rows(conn, DAY_SQL, (vote["day"],))
    base = (vote["bill_number"] or "").split("(")[0]

    def about(row) -> bool:
        return bool(base) and bool(
            re.search(rf"{re.escape(base)}(?!\d)", row["section"] or "")
        )

    ends = [
        i
        for i, row in enumerate(day)
        if announces(row["content"], vote)
        and (not row["section_at"] or row["section_at"] <= vote["voted_at"])
        and (about(row) or not base)
    ]
    end = ends[-1] if ends else None
    if not base:
        if end is None:
            return [], False
        return day[max(0, end - BEFORE) : end + 1], True
    today = [
        row for i, row in enumerate(day) if about(row) and (end is None or i <= end)
    ]
    earlier = [
        row
        for row in _dict_rows(conn, EARLIER_SQL, (vote["day"], f"%{base}%"))
        if about(row)
    ]
    return earlier + today, end is not None


def gather(conn, vote_id: int) -> tuple[dict, list[Source], list[str]]:
    """The vote, the numbered sources and the codes of what is missing."""
    found = _dict_rows(conn, VOTE_SQL, (vote_id,))
    if not found:
        raise LookupError(f"no vote {vote_id} with individual results")
    vote = found[0]
    voted = {
        row["mp_id"]: row["choice"]
        for row in _dict_rows(
            conn, "SELECT mp_id, choice FROM mp_votes WHERE vote_id = %s", (vote_id,)
        )
    }
    lines = [
        ("Klausimas", vote["question"]),
        ("Stadija", vote["stage"]),
        ("Balsuota", vote["formulation"]),
        ("Formuluotė A", vote["formulation_a"]),
        ("Formuluotė B", vote["formulation_b"]),
        ("Rezultatas", vote["result"]),
    ]
    sources = [
        Source(
            0,
            "vote",
            "Balsavimo rezultatai",
            str(vote["day"]),
            vote["page_url"],
            "\n".join(f"{name}: {value}" for name, value in lines if value),
        )
    ]
    gaps = []
    bill = vote["bill_number"]
    texts = _dict_rows(conn, BILL_SQL, (bill,)) if bill else []
    used = 0
    for row in texts:
        if used + len(row["content"]) > BILL_CHARS:
            gaps.append("bill_cut")
            break
        used += len(row["content"])
        sources.append(
            Source(
                len(sources),
                "bill",
                row["title"],
                str(row["doc_date"]),
                row["source_url"],
                row["content"],
            )
        )
    if bill and not texts:
        gaps.append("no_bill_text")
    said, found = debate(conn, vote)
    if not said:
        gaps.append("no_debate")
    elif not found:
        gaps.append("result_not_in_debate")
    # The newest passages matter most: the oldest are left out if all do not fit.
    kept, used = [], 0
    for row in reversed(said):
        used += len(row["content"])
        if used > DEBATE_CHARS:
            gaps.append("debate_cut")
            break
        kept.append(row)
    for row in reversed(kept):
        sources.append(
            Source(
                len(sources),
                "debate",
                row["title"],
                str(row["doc_date"]),
                row["source_url"],
                row["content"],
                row["speaker_name"],
                row["speaker_mp_id"],
                row["fraction"],
                row["content"].startswith("PIRMININK"),
                voted.get(row["speaker_mp_id"]),
            )
        )
    if any(row["draft"] for row in kept):
        gaps.append("draft_stenogram")
    return vote, sources, gaps


# ------------------------------------------------------------------ writing


def model_for(name: str) -> ChatOpenRouter:
    return ChatOpenRouter(
        model=name,
        api_key=OPENROUTER_API_KEY,
        # Claude 5 models refuse the parameter.
        temperature=None if name.startswith("anthropic/claude-sonnet-5") else 0,
        max_tokens=12_000,
        max_retries=2,
        request_timeout=180_000,
        app_title="Seimoteka",
    )


def shown(source: Source) -> str:
    who = f", speaker: {source.speaker}" if source.speaker else ""
    chair = ", chairing the sitting" if source.chair else ""
    return (
        f"[{source.id}] {source.kind}, {source.date}, {source.title}{who}{chair}\n"
        f"{source.text}"
    )


# A sentence that says he or she of a speaker guesses their sex from a name.
GENDERED = re.compile(
    r"\b(?:he|she|his|her|him)\b"
    r"|\b(?:jis|ji)\s+(?:taip pat\s+|pat\s+|dar\s+)?"
    r"(?:sak|teig|tvirtin|klaus|abejo|siūl|man|prid|ragin|aiškin|nurod|pabrėž)"
    r"|\banot\s+jos?\b|\bjos?\s+(?:teigimu|manymu|nuomone|žodžiais|pavyzd)",
    re.IGNORECASE,
)

# What is missing is for `gaps` to say.
ABSENT = re.compile(
    r"\b(?:įraš|šaltin)\w*\s+(?:ne\w+)"
    r"|\b(?:record|sources?)\s+(?:do|does)\s+not\b",
    re.IGNORECASE,
)


def numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+", text))


def verified(claim: Claim, sources: list[Source]) -> tuple[Claim, str | None]:
    """The claim with the quotations its sources really contain, and why it cannot
    stand: it has none, or it states a number that the sources quoted do not."""
    quotes = [
        q
        for q in claim.quotes
        if 0 <= q.source < len(sources)
        and len(plain(q.text)) >= MIN_QUOTE
        and plain(q.text) in plain(sources[q.source].text)
    ]
    checked = Claim(lt=claim.lt, en=claim.en, quotes=quotes)
    if not quotes:
        return checked, "no quotation that is in its source letter for letter"
    cited = [sources[q.source] for q in quotes]
    known = numbers(" ".join(f"{s.text} {s.date}" for s in cited))
    unknown = numbers(f"{claim.lt} {claim.en}") - known
    if unknown:
        listed = ", ".join(sorted(unknown))
        return checked, f"the sources it quotes do not contain the number {listed}"
    if GENDERED.search(claim.en) or GENDERED.search(claim.lt):
        return checked, "it says he or she of a speaker; repeat the name or the role"
    if ABSENT.search(claim.en) or ABSENT.search(claim.lt):
        return checked, "it says what the sources leave out; the page does that"
    return checked, None


def argued(claim: Claim, sources: list[Source]) -> str | None:
    """Why a claim is not one speaker's argument; None when it is."""
    cited = [sources[q.source] for q in claim.quotes]
    if any(s.kind != "debate" for s in cited):
        return "an argument must quote the debate only"
    if any(s.chair for s in cited):
        return "it quotes whoever is chairing"
    speakers = {s.speaker for s in cited}
    if len(speakers) != 1 or not cited[0].speaker:
        return "it quotes more than one speaker"
    parts = cited[0].speaker.split()
    surname = parts[-1].casefold() if parts else ""
    stem = surname[:-2] if len(surname) >= 5 else surname
    # Avoid false positives on surnames matching common verbs (e.g. Balsys -> bals-).
    if (
        stem
        and stem != "bals"
        and re.search(rf"\b{re.escape(stem)}", f"{claim.lt} {claim.en}", re.I)
    ):
        return "it names its speaker; write the reason alone, the page adds the name"
    return None


ONE = ("summary", "voting_for", "voting_against")
MANY = ("proposal", "effect", "next", "supporters", "critics")


def claims(explanation: Explanation) -> list[tuple[str, Claim]]:
    found = [(f, getattr(explanation, f)) for f in ONE if getattr(explanation, f)]
    return found + [(f, c) for f in MANY for c in getattr(explanation, f)]


def check(
    written: Explanation, sources: list[Source], checker
) -> tuple[list[tuple[str, Claim]], list[dict], dict]:
    """The claims that stand, those that do not with the reason, and the usage."""
    kept, dropped = [], []
    for part, claim in claims(written):
        checked, problem = verified(claim, sources)
        if not problem and part in ("supporters", "critics"):
            problem = argued(checked, sources)
        if problem:
            dropped.append({"part": part, "lt": claim.lt, "why": problem})
        else:
            kept.append((part, checked))
    if not kept:
        return [], dropped, dict.fromkeys(usage_of(None), 0)
    beside = "\n\n".join(
        f"CLAIM {i} ({part})\nLT: {claim.lt}\nEN: {claim.en}\nSOURCES:\n"
        + "\n".join(
            shown(sources[n]) for n in sorted({0} | {q.source for q in claim.quotes})
        )
        for i, (part, claim) in enumerate(kept)
    )
    result, usage = structured(
        checker,
        Verdicts,
        [SystemMessage(prompts.CHECK_CLAIMS), HumanMessage(beside)],
        SCHEMA,
    )
    if result is None:  # retry once on malformed checker JSON
        result, more = structured(
            checker,
            Verdicts,
            [SystemMessage(prompts.CHECK_CLAIMS), HumanMessage(beside)],
            SCHEMA,
        )
        usage = {k: usage[k] + more[k] for k in usage}
    if result is None:
        raise ValueError("the check of the claims did not parse")
    verdicts = {v.claim: v for v in result.verdicts}
    passed = []
    for i, (part, claim) in enumerate(kept):
        verdict = verdicts.get(i)
        if verdict and verdict.supported:
            passed.append((part, claim))
        else:
            why = verdict.reason if verdict else "it was not checked"
            dropped.append({"part": part, "lt": claim.lt, "why": why})
    return passed, dropped, usage


def explain(conn, vote_id: int, *, writer=None, checker=None) -> dict:
    """The explanation as stored, with what was dropped and what it cost."""
    vote, sources, gaps = gather(conn, vote_id)
    writer = writer or model_for(CHAT_MODEL)
    checker = checker or model_for(CHECK_MODEL)
    kind = "ALTERNATIVE" if vote["kind"] == "alternative" else "STANDARD"
    task = getattr(prompts, f"EXPLAIN_{kind}")
    if (
        kind == "STANDARD"
        and vote["result"] != "pritarta"
        and vote["total_for"] > vote["total_against"]
    ):
        task += f"\n{prompts.EXPLAIN_SHORT_OF_VOTES}"
    material = "\n\n".join(shown(s) for s in sources)
    messages = [SystemMessage(prompts.EXPLAIN), HumanMessage(f"{task}\n\n{material}")]
    written, usage = structured(writer, Explanation, messages, SCHEMA)
    if written is None:  # a reply cut short or malformed: once more
        written, more = structured(writer, Explanation, messages, SCHEMA)
        usage = {k: usage[k] + more[k] for k in usage}
    if written is None:
        raise ValueError("the model's explanation did not parse")
    passed, dropped, more = check(written, sources, checker)
    usage = {k: usage[k] + more[k] for k in usage}
    looked = False
    refused = list(dropped)
    for _ in range(CORRECTIONS):
        # An empty side is asked about once more, the same for both: "nobody objected"
        # is said on the page only after a second look.
        silent = [
            {"part": part, "lt": "(nothing)", "why": prompts.SECOND_LOOK}
            for part in ("supporters", "critics")
            if (not looked or any(d["part"] == part for d in refused))
            and any(s.kind == "debate" and not s.chair for s in sources)
            and not any(p == part for p, _ in passed)
            and not any(d["part"] == part for d in dropped)
        ]
        looked = True
        dropped = dropped + silent
        if not dropped:
            break
        problems = "\n".join(f"- {d['part']}: {d['lt']}\n  {d['why']}" for d in dropped)
        messages += [
            AIMessage(written.model_dump_json()),
            HumanMessage(f"{prompts.CORRECT}\n{problems}"),
        ]
        again, more = structured(writer, Explanation, messages, SCHEMA)
        usage = {k: usage[k] + more[k] for k in usage}
        if again is None:
            break
        written = again
        # What has passed stays; only what was dropped may be replaced.
        wrong = {d["part"] for d in dropped}
        have = {part for part, _ in passed if part in ONE}
        for part in (*ONE, *MANY):
            if part not in wrong or part in have:
                setattr(again, part, None if part in ONE else [])
        fixed, dropped, more = check(again, sources, checker)
        refused += dropped
        usage = {k: usage[k] + more[k] for k in usage}
        said = {claim.lt for _, claim in passed}
        passed += [(part, claim) for part, claim in fixed if claim.lt not in said]
    parts: dict = {name: None for name in ONE} | {name: [] for name in MANY}
    for part, claim in passed:
        if part in ONE:
            parts[part] = claim.model_dump()
        else:
            parts[part].append(claim.model_dump())
    for part in ("supporters", "critics"):
        if not parts[part] and "no_debate" not in gaps:
            lost = any(d["part"] == part for d in refused)
            # Reasons that were given but did not pass are not "nobody gave any".
            gaps.append(f"{'unverified' if lost else 'no'}_{part}")
    cited = {q.source for _, claim in passed for q in claim.quotes}
    return {
        "vote_id": vote["id"],
        **parts,
        "sources": [
            {k: v for k, v in asdict(sources[n]).items() if k not in ("text", "chair")}
            for n in sorted(cited)
        ],
        "gaps": gaps,
        "read": len(sources),
        "dropped": refused,
        "usage": usage,
    }


# -------------------------------------------------------------------- store

STORE_SQL = """
INSERT INTO vote_explanations (vote_id, content, model, checker)
VALUES (%(id)s, %(content)s, %(model)s, %(checker)s)
ON CONFLICT (vote_id) DO UPDATE SET content = excluded.content,
    model = excluded.model, checker = excluded.checker,
    created_at = now(), reviewed_at = NULL
"""


def store(conn, result: dict) -> None:
    conn.execute(
        STORE_SQL,
        {
            "id": result["vote_id"],
            "content": Jsonb(result),
            "model": result["model"],
            "checker": result["checker"],
        },
    )


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("votes", type=int, nargs="+")
    ap.add_argument("--writer", default=CHAT_MODEL)
    ap.add_argument("--checker", default=CHECK_MODEL)
    ap.add_argument("--dry-run", action="store_true", help="print, store nothing")
    args = ap.parse_args(argv)
    with psycopg.connect(DATABASE_URL, autocommit=True, row_factory=dict_row) as conn:
        for vote_id in args.votes:
            result = explain(
                conn,
                vote_id,
                writer=model_for(args.writer),
                checker=model_for(args.checker),
            )
            result |= {"model": args.writer, "checker": args.checker}
            print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
            if not args.dry_run:
                if result["summary"] is None:
                    raise SystemExit(f"{vote_id}: no summary passed the checks")
                store(conn, result)


if __name__ == "__main__":
    # argparse reads a leading minus as an option; vote ids are negative numbers,
    # which it accepts because no option here looks like one.
    main()
