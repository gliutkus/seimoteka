"""The promise tracker: a list's 2024 programme passages, the bills a search found
on the same subject (rag/promises.py), and what happened to those bills: the
stages the agenda records, every vote with individual results, and how the MPs the
list nominated voted. All SQL, the same for every list.

Votes are read as they are asked for, so a new vote on a paired bill appears
without pairing again. Nothing here says whether a promise was kept.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .record import dicts

LIST_SQL = """
SELECT p.list_no, p.party,
       (SELECT count(*) FROM mps WHERE nominated_by = p.party AND term_id = 10)
           AS nominees,
       (SELECT max(doc_date) FROM documents WHERE doc_type = 'bill')
           AS bill_texts_until,
       (SELECT (max(voted_at) AT TIME ZONE 'Europe/Vilnius')::date FROM votes)
           AS votes_until
FROM programme_passages p WHERE p.list_no = %s LIMIT 1
"""

PASSAGES_SQL = """
SELECT passage, page, heading, content AS text, source_url AS source
FROM programme_passages WHERE list_no = %s ORDER BY passage
"""

# A pair a person checked and found to be about something else is not shown.
MATCHES_SQL = """
SELECT passage, bill, sentence, bill_number, title, section, excerpt,
       source_url AS source, related IS TRUE AS reviewed, reviewed_on,
       note_lt, note_en
FROM promise_matches
WHERE list_no = %s AND related IS DISTINCT FROM false
"""

# Every version of a bill is one bill: XVP-374, XVP-374(2) and XVP-374(3).
STAGES_SQL = r"""
SELECT DISTINCT regexp_replace(a.bill_number, '\(\d+\)$', '') AS bill,
       (s.starts_at AT TIME ZONE 'Europe/Vilnius')::date AS day,
       a.stage, a.bill_number, s.page_url AS source
FROM agenda_items a JOIN sittings s ON s.id = a.sitting_id
WHERE regexp_replace(a.bill_number, '\(\d+\)$', '') = ANY(%s)
  AND a.stage IS NOT NULL AND s.starts_at <= now()
ORDER BY day, a.bill_number, a.stage
"""

# motion: what a vote decided. 'bill': the whole bill, after it was presented or
# debated, or its adoption. 'reject': whether to turn the bill down, where a vote
# for is a vote against the bill. 'other': an amendment, an article, procedure.
VOTES_SQL = r"""
WITH found AS (
    SELECT v.*, regexp_replace(coalesce(v.bill_number, ai.bill_number),
                               '\(\d+\)$', '') AS bill,
           coalesce(v.bill_number, ai.bill_number) AS version, ai.stage
    FROM votes v LEFT JOIN agenda_items ai ON ai.id = v.agenda_item_id
    WHERE v.has_individual_results
      AND regexp_replace(coalesce(v.bill_number, ai.bill_number),
                         '\(\d+\)$', '') = ANY(%(bills)s)
)
SELECT v.bill, v.id AS vote_id, v.version AS bill_number, v.stage, v.result,
       to_char(v.voted_at AT TIME ZONE 'Europe/Vilnius', 'YYYY-MM-DD HH24:MI')
           AS voted_at,
       v.formulation, v.formulation_a, v.formulation_b,
       CASE WHEN concat_ws(' ', v.formulation, v.formulation_a, v.formulation_b)
                 ~* '\matmesti\M' THEN 'reject'
            WHEN v.formulation ~* 'pasiūlym|straipsnio priėmim' THEN 'other'
            WHEN v.formulation ~* '\m(po (pateikimo|svarstymo)|priėmimo)\M'
                 THEN 'bill'
            ELSE 'other' END AS motion,
       v.total_for, v.total_against, v.total_abstain, v.page_url AS source,
       n.uz, n.pries, n.susilaike, n.a, n.b, n.nebalsavo
FROM found v
CROSS JOIN LATERAL (
    SELECT count(*) FILTER (WHERE mv.choice = 'uz') AS uz,
           count(*) FILTER (WHERE mv.choice = 'pries') AS pries,
           count(*) FILTER (WHERE mv.choice = 'susilaike') AS susilaike,
           count(*) FILTER (WHERE mv.choice = 'a') AS a,
           count(*) FILTER (WHERE mv.choice = 'b') AS b,
           count(*) FILTER (WHERE mv.choice = 'nebalsavo') AS nebalsavo
    FROM mp_votes mv JOIN mps m ON m.id = mv.mp_id
    WHERE mv.vote_id = v.id AND m.nominated_by = %(party)s AND m.term_id = 10
) n
ORDER BY v.voted_at DESC, v.id
"""


class NomineeVotes(BaseModel):
    """How the MPs the list nominated in 2024 voted, whatever their fraction."""

    uz: int
    pries: int
    susilaike: int
    a: int
    b: int
    nebalsavo: int


class PromiseVote(NomineeVotes):
    vote_id: int
    voted_at: str
    bill_number: str
    stage: str | None
    motion: Literal["bill", "reject", "other"]
    formulation: str | None
    formulation_a: str | None
    formulation_b: str | None
    result: str | None
    total_for: int
    total_against: int
    total_abstain: int
    source: str


class BillStage(BaseModel):
    day: date
    stage: str
    bill_number: str
    source: str


class PromiseBill(BaseModel):
    bill: str
    bill_number: str
    title: str
    sentence: str
    section: str | None
    excerpt: str
    source: str
    reviewed: bool
    reviewed_on: date | None
    note_lt: str | None
    note_en: str | None
    stages: list[BillStage]
    votes: list[PromiseVote]


class PromisePassage(BaseModel):
    passage: int
    page: int
    heading: str | None
    text: str
    source: str
    bills: list[PromiseBill]


class Promises(BaseModel):
    list_no: int
    party: str
    nominees: int
    bill_texts_until: date | None
    votes_until: date | None
    passages: list[PromisePassage]


def promises(conn, list_no: int) -> dict | None:
    found = dicts(conn, LIST_SQL, (list_no,))
    if not found:
        return None
    matches = dicts(conn, MATCHES_SQL, (list_no,))
    bills = sorted({m["bill"] for m in matches})
    stages, votes = {}, {}
    for row in dicts(conn, STAGES_SQL, (bills,)):
        stages.setdefault(row.pop("bill"), []).append(row)
    params = {"bills": bills, "party": found[0]["party"]}
    for row in dicts(conn, VOTES_SQL, params):
        votes.setdefault(row.pop("bill"), []).append(row)
    by_passage: dict[int, list[dict]] = {}
    for m in matches:
        m["stages"] = stages.get(m["bill"], [])
        m["votes"] = votes.get(m["bill"], [])
        by_passage.setdefault(m["passage"], []).append(m)
    for pairs in by_passage.values():
        # Checked first, then the bill the Seimas took up last: an order that
        # says nothing about which way anyone voted.
        pairs.sort(key=lambda m: m["bill"])
        pairs.sort(
            key=lambda m: max((s["day"] for s in m["stages"]), default=date.min),
            reverse=True,
        )
        pairs.sort(key=lambda m: not m["reviewed"])
    passages = [
        {**p, "bills": by_passage.get(p["passage"], [])}
        for p in dicts(conn, PASSAGES_SQL, (list_no,))
    ]
    return {**found[0], "passages": passages}


def router(connection) -> APIRouter:
    Conn = Annotated[psycopg.Connection, Depends(connection)]
    api = APIRouter(prefix="/api")

    @api.get("/promises/{list_no}")
    def get_promises(list_no: int, conn: Conn) -> Promises:
        """A 2024 list's programme passages with the bills found on the same
        subject and the votes on them. 404 until the pairs are loaded."""
        found = promises(conn, list_no)
        if found is None:
            raise HTTPException(404, "No programme loaded for this list.")
        return Promises(**found)

    return api
