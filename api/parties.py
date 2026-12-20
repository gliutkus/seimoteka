"""The record of the MPs a party nominated: how they voted across the term, where
they differed, what each did, and their mandates and parliamentary groups.

Everyone here is found through `mps.nominated_by`, the list or party that put them
forward in 2024. That is neither party membership nor a parliamentary group: no
source in the database has dated party membership, so none is stated.

All SQL, live, and the same for every party and MP. Rules for every figure:
- only votes with individual results count;
- "nebalsavo" means no vote in the record. It never means absent, and it is kept
  apart from choices;
- an abstention is a choice. MPs agree or differ only where two or more chose;
- a vote held during an MP's mandate that does not list them is a gap in the
  record ("unlisted"), not a vote they missed;
- a speech is an uninterrupted turn under one agenda item. Turns spoken while
  chairing the sitting are left out, as in api/record.py.
"""

from datetime import date
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from ingest.config import TERM_ID

from . import limits, record

# ---------------------------------------------------------------------- votes

# One row per vote held while an MP of the party was in office, with the party's
# counts. `unlisted` are its MPs in office that day whom the record leaves out.
# Every word of the search must occur in the vote's text, letters without marks.
VOTES_SQL = """
WITH cohort AS MATERIALIZED (
    SELECT id, date_from, coalesce(date_to, 'infinity') AS date_to
    FROM mps WHERE term_id = %(term)s AND nominated_by = %(party)s
), found AS MATERIALIZED (
    SELECT * FROM (
        SELECT v.id, v.voted_at, v.kind, v.formulation, v.formulation_a,
               v.formulation_b, v.result, v.page_url AS source, ai.stage,
               (v.voted_at AT TIME ZONE 'Europe/Vilnius')::date AS day,
               coalesce(v.question, al.title, v.formulation) AS subject,
               coalesce(v.bill_number, ai.bill_number) AS bill_number
        FROM votes v
        LEFT JOIN agenda_items ai ON ai.id = v.agenda_item_id
        LEFT JOIN agenda_lines al ON al.id = v.agenda_line_id
        WHERE v.has_individual_results AND v.term_id = %(term)s
    ) v
    WHERE (%(since)s::date IS NULL OR day >= %(since)s)
      AND (%(until)s::date IS NULL OR day <= %(until)s)
      AND (%(stage)s::text IS NULL OR coalesce(stage, 'none') = %(stage)s)
      AND NOT EXISTS (
        SELECT 1
        FROM unnest(string_to_array(
            translate(lower(%(q)s), 'ąčęėįšųūž', 'aceeisuuz'), ' ')) AS word
        WHERE strpos(translate(lower(concat_ws(' ', subject, formulation,
            formulation_a, formulation_b, bill_number)),
            'ąčęėįšųūž', 'aceeisuuz'), word) = 0)
), choices AS MATERIALIZED (
    SELECT mv.vote_id, mv.mp_id, mv.choice,
           f.day BETWEEN c.date_from AND c.date_to AS in_office
    FROM mp_votes mv JOIN cohort c ON c.id = mv.mp_id
    JOIN found f ON f.id = mv.vote_id
), counted AS (
    SELECT vote_id, count(*) AS listed,
           count(*) FILTER (WHERE in_office) AS listed_in_office,
           count(*) FILTER (WHERE choice = 'uz') AS uz,
           count(*) FILTER (WHERE choice = 'pries') AS pries,
           count(*) FILTER (WHERE choice = 'susilaike') AS susilaike,
           count(*) FILTER (WHERE choice = 'a') AS a,
           count(*) FILTER (WHERE choice = 'b') AS b,
           count(*) FILTER (WHERE choice = 'nebalsavo') AS nebalsavo
    FROM choices GROUP BY vote_id
), tallied AS (
    SELECT f.*, coalesce(listed, 0) AS listed, coalesce(uz, 0) AS uz,
           coalesce(pries, 0) AS pries, coalesce(susilaike, 0) AS susilaike,
           coalesce(a, 0) AS a, coalesce(b, 0) AS b,
           coalesce(nebalsavo, 0) AS nebalsavo,
           coalesce(listed - nebalsavo, 0) AS "cast",
           greatest(uz, pries, susilaike, a, b) AS top,
           (SELECT count(*) FROM cohort WHERE f.day BETWEEN date_from AND date_to)
               - coalesce(listed_in_office, 0) AS unlisted
    FROM found f LEFT JOIN counted ON counted.vote_id = f.id
), party_votes AS MATERIALIZED (
    SELECT *, CASE WHEN "cast" < 2 THEN 'few' WHEN top = "cast" THEN 'unanimous'
                   ELSE 'split' END AS pattern,
           -- Two or more choices share the highest count.
           "cast" >= 2 AND 1 < (SELECT count(*) FROM unnest(
               ARRAY[uz, pries, susilaike, a, b]) AS n WHERE n = top) AS tied
    FROM tallied WHERE listed + unlisted > 0
)
"""

TOTALS_SQL = (
    VOTES_SQL
    + """
SELECT count(*) AS votes, coalesce(sum(listed), 0) AS listed,
       coalesce(sum("cast"), 0) AS "cast",
       coalesce(sum(nebalsavo), 0) AS nebalsavo,
       coalesce(sum(unlisted), 0) AS unlisted,
       count(*) FILTER (WHERE pattern <> 'few') AS compared,
       count(*) FILTER (WHERE pattern = 'unanimous') AS unanimous,
       count(*) FILTER (WHERE pattern = 'split') AS split,
       count(*) FILTER (WHERE tied) AS tied,
       count(*) FILTER (WHERE pattern = 'few') AS few
FROM party_votes
"""
)

# Motion against motion is another question than for or against, so the choices
# are added up apart. NULL kind: the vote page was never read, so "for" and
# "against" may stand for A and B.
KINDS_SQL = (
    VOTES_SQL
    + """
SELECT coalesce(kind, 'unknown') AS kind, count(*) AS votes, sum(uz) AS uz,
       sum(pries) AS pries, sum(susilaike) AS susilaike, sum(a) AS a, sum(b) AS b
FROM party_votes GROUP BY kind ORDER BY count(*) DESC, 1
"""
)

STAGES_SQL = """
SELECT coalesce(ai.stage, 'none') AS stage, count(*) AS votes
FROM votes v LEFT JOIN agenda_items ai ON ai.id = v.agenda_item_id
WHERE v.has_individual_results AND v.term_id = %(term)s
GROUP BY 1 ORDER BY 2 DESC, 1
"""

# The roll calls behind any total. With an MP, `choice` is about that MP; with a
# second MP, `pair` is about the two of them.
ROLL_CALLS_SQL = (
    VOTES_SQL
    + """
, matching AS (
    SELECT p.*, one.choice AS mp_choice, two.choice AS other_choice
    FROM party_votes p
    LEFT JOIN choices one ON one.vote_id = p.id AND one.mp_id = %(mp)s
    LEFT JOIN choices two ON two.vote_id = p.id AND two.mp_id = %(other)s
    WHERE (%(pattern)s::text IS NULL OR pattern = %(pattern)s
           OR (%(pattern)s = 'compared' AND pattern <> 'few')
           OR (%(pattern)s = 'tied' AND tied))
      AND (%(kind)s::text IS NULL OR coalesce(kind, 'unknown') = %(kind)s)
      AND (%(mp)s::bigint IS NULL OR EXISTS (
            SELECT 1 FROM cohort c WHERE c.id = %(mp)s
              AND (one.choice IS NOT NULL OR p.day BETWEEN c.date_from AND c.date_to)))
      AND CASE
        WHEN %(choice)s::text IS NULL THEN true
        WHEN %(mp)s::bigint IS NOT NULL THEN CASE %(choice)s
            WHEN 'unlisted' THEN one.choice IS NULL
            WHEN 'listed' THEN one.choice IS NOT NULL
            WHEN 'cast' THEN one.choice <> 'nebalsavo'
            ELSE one.choice = %(choice)s END
        ELSE CASE %(choice)s
            WHEN 'unlisted' THEN unlisted WHEN 'listed' THEN listed
            WHEN 'cast' THEN "cast" WHEN 'uz' THEN uz WHEN 'pries' THEN pries
            WHEN 'susilaike' THEN susilaike WHEN 'a' THEN a WHEN 'b' THEN b
            ELSE nebalsavo END > 0 END
      AND CASE %(pair)s::text
        WHEN 'both' THEN one.choice <> 'nebalsavo' AND two.choice <> 'nebalsavo'
        WHEN 'same' THEN one.choice = two.choice AND one.choice <> 'nebalsavo'
        WHEN 'different' THEN one.choice <> two.choice
            AND one.choice <> 'nebalsavo' AND two.choice <> 'nebalsavo'
        WHEN 'one' THEN (one.choice = 'nebalsavo') <> (two.choice = 'nebalsavo')
        ELSE true END
)
SELECT id AS vote_id, day AS date, subject, formulation, formulation_a,
       formulation_b, kind, stage, bill_number, result, source, listed, "cast",
       unlisted, pattern, tied, mp_choice, other_choice,
       jsonb_build_object('uz', uz, 'pries', pries, 'susilaike', susilaike,
                          'a', a, 'b', b, 'nebalsavo', nebalsavo) AS choices,
       count(*) OVER () AS total
FROM matching ORDER BY voted_at DESC, id LIMIT %(limit)s OFFSET %(offset)s
"""
)

# Every pair of the party's MPs, also those who never both voted.
PAIRS_SQL = (
    VOTES_SQL
    + """
, met AS (
    SELECT x.mp_id AS one, y.mp_id AS two,
           count(*) FILTER (WHERE x.choice <> 'nebalsavo'
                              AND y.choice <> 'nebalsavo') AS both_voted,
           count(*) FILTER (WHERE x.choice = y.choice
                              AND x.choice <> 'nebalsavo') AS same,
           count(*) FILTER (WHERE (x.choice = 'nebalsavo')
                              <> (y.choice = 'nebalsavo')) AS only_one
    FROM choices x JOIN choices y ON y.vote_id = x.vote_id AND x.mp_id < y.mp_id
    GROUP BY 1, 2
)
SELECT one.id AS mp, two.id AS other, coalesce(both_voted, 0) AS both_voted,
       coalesce(same, 0) AS same, coalesce(only_one, 0) AS only_one
FROM cohort one JOIN cohort two ON one.id < two.id
LEFT JOIN met ON met.one = one.id AND met.two = two.id
ORDER BY 1, 2
"""
)

# -------------------------------------------------------------------- members

# Passages become speeches: one that directly follows another by the same MP
# under the same agenda item continues it (long turns are stored in pieces).
TURNS_SQL = """
turns AS (
    SELECT * FROM (
        SELECT s.*, lag(ordinal) OVER w IS DISTINCT FROM ordinal - 1
                 OR lag(section) OVER w IS DISTINCT FROM section AS opens
        FROM spoken s WINDOW w AS (PARTITION BY mp_id, document_id ORDER BY ordinal)
    ) pieces WHERE opens
)"""
SPOKEN_SQL = """
spoken AS MATERIALIZED (
    SELECT c.speaker_mp_id AS mp_id, c.document_id, c.ordinal, c.section,
           c.section_at, c.doc_date, c.content, c.source_url
    FROM chunks c
    WHERE c.speaker_mp_id IN (SELECT id FROM cohort) AND c.doc_type = 'stenogram'
      AND c.content !~ '^PIRMININK(AS|Ė)\\M'
)"""
# The transcript prints a parliamentary group for an MP, and one part of a
# double surname with the right initial: probably that MP, but not attributed.
UNMATCHED_SQL = """
spoken AS MATERIALIZED (
    SELECT m.id AS mp_id, c.document_id, c.ordinal, c.section,
           c.section_at, c.doc_date, c.content, c.source_url
    FROM chunks c JOIN cohort m
      ON c.doc_date BETWEEN m.date_from AND coalesce(m.date_to, 'infinity')
     AND m.last_name LIKE '%%-%%'
     AND left(c.speaker_name, 1) = left(m.first_name, 1)
     AND lower(split_part(c.speaker_name, '. ', 2))
         = ANY (string_to_array(lower(m.last_name), '-'))
    WHERE c.speaker_mp_id IS NULL AND c.doc_type = 'stenogram'
      AND c.fraction IN (SELECT abbrev FROM fractions)
      AND c.content !~ '^PIRMININK(AS|Ė)\\M'
)"""

ACTIVITY_SQL = f"""
WITH cohort AS MATERIALIZED (
    SELECT * FROM mps WHERE term_id = %(term)s AND nominated_by = %(party)s
), held AS MATERIALIZED (
    SELECT id, (voted_at AT TIME ZONE 'Europe/Vilnius')::date AS day
    FROM votes WHERE has_individual_results AND term_id = %(term)s
), ballots AS (
    SELECT mv.mp_id, count(*) AS listed,
           count(*) FILTER (WHERE choice <> 'nebalsavo') AS "cast"
    FROM mp_votes mv JOIN held ON held.id = mv.vote_id
    WHERE mv.mp_id IN (SELECT id FROM cohort) GROUP BY 1
), transcripts AS MATERIALIZED (
    SELECT DISTINCT d.id, d.doc_date AS day FROM documents d
    WHERE d.doc_type = 'stenogram' AND d.term_id IS NOT DISTINCT FROM %(term)s
      AND EXISTS (SELECT 1 FROM chunks c WHERE c.document_id = d.id)
), {SPOKEN_SQL}, {TURNS_SQL}, speeches AS (
    SELECT mp_id, count(*) AS n FROM turns GROUP BY 1
), bodies AS (
    SELECT mp_id, count(DISTINCT body_name) FILTER (WHERE committee) AS committees,
           count(DISTINCT body_name) FILTER (WHERE committee AND date_to IS NULL)
               AS committees_now,
           count(DISTINCT body_name) FILTER (WHERE commission) AS commissions,
           count(DISTINCT body_name) FILTER (WHERE commission AND date_to IS NULL)
               AS commissions_now
    FROM (SELECT *, body_name ~* 'komitetas$' AS committee,
                 body_name ~* 'komisija$' AS commission FROM mp_positions) p
    GROUP BY 1
), counted AS (
    SELECT m.id AS mp_id, m.full_name AS name, m.last_name, m.first_name,
           m.date_from, m.date_to,
           least(coalesce(m.date_to, 'infinity'),
                 (SELECT max(day) FROM held)) - m.date_from + 1 AS days,
           (SELECT count(*) FROM held WHERE day BETWEEN m.date_from
                AND coalesce(m.date_to, 'infinity')) AS held,
           (SELECT count(*) FROM transcripts WHERE day BETWEEN m.date_from
                AND coalesce(m.date_to, 'infinity')) AS transcripts,
           (SELECT count(DISTINCT day) FROM held WHERE day BETWEEN m.date_from
                AND coalesce(m.date_to, 'infinity')
                AND day NOT IN (SELECT day FROM transcripts)) AS days_untranscribed
    FROM cohort m
)
SELECT c.mp_id, name, date_from, date_to, days, held,
       coalesce(b.listed, 0) AS listed, coalesce(b."cast", 0) AS "cast",
       held - coalesce(b.listed, 0) AS unlisted,
       c.transcripts, days_untranscribed,
       CASE WHEN c.transcripts > 0 THEN coalesce(s.n, 0) END AS speeches,
       coalesce(committees, 0) AS committees,
       coalesce(committees_now, 0) AS committees_now,
       coalesce(commissions, 0) AS commissions,
       coalesce(commissions_now, 0) AS commissions_now
FROM counted c LEFT JOIN ballots b USING (mp_id) LEFT JOIN speeches s USING (mp_id)
LEFT JOIN bodies USING (mp_id)
ORDER BY last_name, first_name
"""

UNMATCHED_COUNT_SQL = f"""
WITH cohort AS (
    SELECT * FROM mps WHERE term_id = %(term)s AND nominated_by = %(party)s
), {UNMATCHED_SQL}, {TURNS_SQL}
SELECT mp_id, count(*) AS n FROM turns GROUP BY 1
"""


def speeches_sql(attributed: bool) -> str:
    return f"""
WITH cohort AS (SELECT * FROM mps WHERE id = %(mp)s),
{SPOKEN_SQL if attributed else UNMATCHED_SQL}, {TURNS_SQL}
SELECT t.doc_date AS date, t.section, d.title, t.content, t.source_url AS source,
       count(*) OVER () AS total
FROM turns t JOIN documents d ON d.id = t.document_id
ORDER BY t.doc_date DESC, t.section_at DESC NULLS LAST, t.document_id DESC,
         t.ordinal DESC
LIMIT %(limit)s OFFSET %(offset)s
"""


POSITIONS_SQL = """
SELECT mp_id, body_name AS body, role, date_from, date_to FROM mp_positions
WHERE mp_id = %s ORDER BY date_from DESC, body_name, role
"""

# Consecutive roles in one group are one stay in it: the roster starts a new row
# when a member's role changes, on the same or the next day.
GROUPS_SQL = """
WITH rows AS (
    SELECT *, coalesce(date_from > 1 + max(coalesce(date_to, 'infinity')) OVER (
               PARTITION BY mp_id, fraction_id ORDER BY date_from
               ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), true) AS opens
    FROM mp_fractions WHERE mp_id IN (
        SELECT id FROM mps WHERE term_id = %(term)s AND nominated_by = %(party)s)
), stays AS (
    SELECT *, count(*) FILTER (WHERE opens) OVER (
               PARTITION BY mp_id, fraction_id ORDER BY date_from) AS stay
    FROM rows
)
SELECT s.mp_id, f.abbrev, f.name, min(s.date_from) AS date_from,
       CASE WHEN bool_or(s.date_to IS NULL) THEN NULL ELSE max(s.date_to) END
           AS date_to
FROM stays s JOIN fractions f ON f.id = s.fraction_id
GROUP BY s.mp_id, f.abbrev, f.name, s.fraction_id, s.stay
ORDER BY s.mp_id, min(s.date_from), max(s.date_to) NULLS LAST
"""

MANDATES_SQL = """
SELECT m.id AS mp_id, m.full_name AS name, m.elected_via, m.constituency,
       m.date_from, m.date_to, m.source_url AS source,
       m.date_from > (SELECT min(date_from) FROM mps WHERE term_id = %(term)s)
           AS joined_later
FROM mps m WHERE m.term_id = %(term)s AND m.nominated_by = %(party)s
ORDER BY m.last_name, m.first_name
"""

# What the figures reach to. Members, posts and groups come from one roster;
# votes have since come from a portal that also names MPs the roster lacks.
COVERAGE_SQL = """
SELECT (SELECT max(voted_at AT TIME ZONE 'Europe/Vilnius')::date FROM votes
        WHERE has_individual_results AND term_id = %(term)s) AS votes_through,
       (SELECT max(doc_date) FROM documents WHERE doc_type = 'stenogram')
           AS transcripts_through,
       (SELECT left(value, 10)::date FROM dataset_meta
        WHERE key = 'roster_generated_at') AS roster_at,
       (SELECT string_to_array(value, '; ') FROM dataset_meta
        WHERE key = 'portal_unlisted' AND value <> '') AS not_on_roster
"""


# --------------------------------------------------------------------- answers


class Coverage(BaseModel):
    votes_through: date | None
    transcripts_through: date | None
    roster_at: date | None
    not_on_roster: list[str] | None


class KindTotals(BaseModel):
    kind: Literal["standard", "alternative", "unknown"]
    votes: int
    uz: int
    pries: int
    susilaike: int
    a: int
    b: int


class StageCount(BaseModel):
    stage: str
    votes: int


class PartyVoting(BaseModel):
    votes: int
    listed: int
    cast: int
    nebalsavo: int
    unlisted: int
    compared: int
    unanimous: int
    split: int
    tied: int
    few: int
    kinds: list[KindTotals]
    stages: list[StageCount]
    coverage: Coverage


class RollCall(BaseModel):
    vote_id: int
    date: date
    subject: str | None
    formulation: str | None
    formulation_a: str | None
    formulation_b: str | None
    kind: str | None
    stage: str | None
    bill_number: str | None
    result: str | None
    source: str
    listed: int
    cast: int
    unlisted: int
    pattern: Literal["unanimous", "split", "few"]
    tied: bool
    choices: dict[str, int]
    mp_choice: str | None
    other_choice: str | None


class RollCalls(BaseModel):
    total: int
    items: list[RollCall]


class Pair(BaseModel):
    mp: int
    other: int
    both_voted: int
    same: int
    only_one: int


class NamedMp(BaseModel):
    mp_id: int
    name: str


class Pairs(BaseModel):
    members: list[NamedMp]
    pairs: list[Pair]


class Activity(BaseModel):
    mp_id: int
    name: str
    date_from: date
    date_to: date | None
    days: int
    held: int
    listed: int
    cast: int
    unlisted: int
    transcripts: int
    days_untranscribed: int
    speeches: int | None
    speeches_unmatched: int
    committees: int
    committees_now: int
    commissions: int
    commissions_now: int


class PartyActivity(BaseModel):
    members: list[Activity]
    coverage: Coverage


class Turn(BaseModel):
    date: date | None
    title: str | None
    section: str | None
    excerpt: str
    source: str | None


class Turns(BaseModel):
    total: int
    items: list[Turn]


class Post(BaseModel):
    body: str
    role: str
    date_from: date
    date_to: date | None


class GroupStay(BaseModel):
    abbrev: str | None
    name: str
    date_from: date
    date_to: date | None


class Mandate(BaseModel):
    mp_id: int
    name: str
    elected_via: str | None
    constituency: str | None
    date_from: date
    date_to: date | None
    joined_later: bool
    source: str | None
    groups: list[GroupStay]


class PartyHistory(BaseModel):
    members: list[Mandate]
    coverage: Coverage


class Filters(BaseModel):
    party: str = Query(max_length=200)
    since: date | None = None
    until: date | None = None
    q: str = Query("", max_length=100)
    stage: str | None = Query(None, max_length=100)

    def params(self) -> dict:
        words = " ".join(self.q.split())
        stage = self.stage or None
        return {**self.model_dump(), "q": words, "stage": stage, "term": TERM_ID}


def coverage(conn) -> dict:
    return record.dicts(conn, COVERAGE_SQL, {"term": TERM_ID})[0]


def of(party: str) -> dict:
    return {"party": party, "term": TERM_ID}


def members(conn, party: str) -> list[dict]:
    """The MPs a party nominated. Those who stood by themselves share a label, not
    a party, so there is no such party."""
    found = record.dicts(conn, MANDATES_SQL, of(party))
    if not found or party.startswith("Išsikėlė"):
        raise HTTPException(404, "No MPs nominated by this party.")
    return found


def paged(rows: list[dict]) -> int:
    return rows[0]["total"] if rows else 0


# Filters and the state of the record -> pairs: about a second of SQL for the
# largest party. Anyone may ask, with any words to search for, so each address gets
# PAIRS_PER_HOUR filters that are not kept yet.
_PAIRS = record.Cache(100, record.CACHE_SECONDS)
PAIRS_PER_HOUR = limits._env_int("PAIRS_PER_HOUR", 120)
new_pairs = limits.Window(PAIRS_PER_HOUR)


def pairs(conn, params: dict, address: str) -> list[dict]:
    key = (*record._votes_state(conn), *sorted((k, str(v)) for k, v in params.items()))

    def work() -> list[dict]:
        limits.per_address(new_pairs, address)
        return record.dicts(conn, PAIRS_SQL, params)

    return _PAIRS.get(key, work)


def router(connection, address) -> APIRouter:
    Conn = Annotated[psycopg.Connection, Depends(connection)]
    Filter = Annotated[Filters, Depends()]
    Limit = Annotated[int, Query(ge=1, le=100)]
    Offset = Annotated[int, Query(ge=0, le=100_000)]
    api = APIRouter(prefix="/api")

    @api.get("/party/voting")
    def voting(conn: Conn, filters: Filter) -> PartyVoting:
        """How the MPs a party nominated voted, in the votes the filters leave."""
        members(conn, filters.party)
        params = filters.params()
        return PartyVoting(
            **record.dicts(conn, TOTALS_SQL, params)[0],
            kinds=record.dicts(conn, KINDS_SQL, params),
            stages=record.dicts(conn, STAGES_SQL, params),
            coverage=coverage(conn),
        )

    @api.get("/party/votes")
    def roll_calls(
        conn: Conn,
        filters: Filter,
        pattern: Literal["unanimous", "split", "few", "compared", "tied"] | None = None,
        kind: Literal["standard", "alternative", "unknown"] | None = None,
        choice: Literal[
            "uz",
            "pries",
            "susilaike",
            "a",
            "b",
            "nebalsavo",
            "cast",
            "listed",
            "unlisted",
        ]
        | None = None,
        mp: int | None = None,
        other: int | None = None,
        pair: Literal["both", "same", "different", "one"] | None = None,
        limit: Limit = 20,
        offset: Offset = 0,
    ) -> RollCalls:
        """The roll calls behind a total, newest first."""
        members(conn, filters.party)
        rows = record.dicts(
            conn,
            ROLL_CALLS_SQL,
            {
                **filters.params(),
                "pattern": pattern,
                "kind": kind,
                "choice": choice,
                "mp": mp,
                "other": other,
                "pair": pair,
                "limit": limit,
                "offset": offset,
            },
        )
        return RollCalls(total=paged(rows), items=rows)

    @api.get("/party/pairs")
    def voting_pairs(conn: Conn, filters: Filter, request: Request) -> Pairs:
        """How often each two of the party's MPs made the same choice, of the votes
        both voted in."""
        people = members(conn, filters.party)
        found = pairs(conn, filters.params(), address(request))
        return Pairs(members=people, pairs=found)

    @api.get("/party/activity")
    def activity(conn: Conn, party: str) -> PartyActivity:
        """What the record holds for each MP, for their own time in office."""
        members(conn, party)
        unmatched = {
            r["mp_id"]: r["n"]
            for r in record.dicts(conn, UNMATCHED_COUNT_SQL, of(party))
        }
        rows = record.dicts(conn, ACTIVITY_SQL, of(party))
        return PartyActivity(
            members=[
                {**r, "speeches_unmatched": unmatched.get(r["mp_id"], 0)} for r in rows
            ],
            coverage=coverage(conn),
        )

    @api.get("/party/history")
    def history(conn: Conn, party: str) -> PartyHistory:
        """Mandates and dated parliamentary groups. Not party membership."""
        people = members(conn, party)
        stays: dict[int, list[dict]] = {}
        for row in record.dicts(conn, GROUPS_SQL, of(party)):
            stays.setdefault(row["mp_id"], []).append(row)
        return PartyHistory(
            members=[{**p, "groups": stays.get(p["mp_id"], [])} for p in people],
            coverage=coverage(conn),
        )

    @api.get("/mps/{mp_id}/speeches")
    def speeches(
        mp_id: int,
        conn: Conn,
        attributed: bool = True,
        limit: Limit = 10,
        offset: Offset = 0,
    ) -> Turns:
        """An MP's speeches in sittings, newest first, without turns as the chair.
        attributed=false: turns printed under one part of their double surname."""
        rows = record.dicts(
            conn,
            speeches_sql(attributed),
            {"mp": mp_id, "limit": limit, "offset": offset},
        )
        return Turns(
            total=paged(rows),
            items=[{**r, "excerpt": record.excerpt(r["content"])} for r in rows],
        )

    @api.get("/mps/{mp_id}/positions")
    def positions(mp_id: int, conn: Conn) -> list[Post]:
        """Every post an MP has held this term, with its dates."""
        return record.dicts(conn, POSITIONS_SQL, (mp_id,))

    return api
