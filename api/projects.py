"""Bills, resolutions and amendments by who submitted them, as their texts say
(ingest.submitters), with how far each got in the chamber. Read-only, and the same
for every MP and every nominating list.

A project is counted once across its texts: XVP-238, its revision XVP-238(2) and
XVP-238GR, the law the President returned, are one. Signers stay with the text that
prints them. `capacity` keeps three things apart: a member's own signature, the
Speaker's or a deputy's, and one made for a committee or another body.

Progress is the latest stage the agenda or a vote records, and the outcome a vote
that decided the project; neither is inferred from anything else, so a project
passed or dropped without a recorded vote has none.
"""

from datetime import date
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, Depends, Query
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from ingest.config import TERM_ID

Capacity = Literal["member", "office", "body"]
Kind = Literal["law", "amendment", "resolution", "political_resolution"]
Outcome = Literal[
    "adopted",
    "not_adopted",
    "no_decision",
    "rejected",
    "returned",
    "not_approved",
    "veto_upheld",
]


class Signer(BaseModel):
    name: str | None = Field(description="Null when only a body is named.")
    mp_id: int | None = Field(description="Null when the printed name is no MP's.")
    nominated_by: str | None
    capacity: Capacity
    role: str | None = Field(description="As printed; null when none is.")
    withdrawn: bool


class ProjectText(BaseModel):
    number: str
    first_considered: date | None
    url: str
    statement: Literal["named", "blank", "none"] | None = Field(
        description="What the text says of its submitter: names, an empty line, or "
        "nothing. Null when the text has not been read."
    )
    unnamed_role: str | None
    signers: list[Signer]


class ProjectProgress(BaseModel):
    stage: str
    day: date


class Decision(BaseModel):
    outcome: Outcome
    day: date
    vote_id: int
    motion: str | None
    result: str
    has_page: bool = Field(description="Whether this site has a page for the vote.")


class Project(BaseModel):
    project: str
    title: str
    kind: Kind
    first_considered: date | None
    earlier_term: bool = Field(description="Registered before this term (XIVP-).")
    progress: ProjectProgress | None
    decision: Decision | None
    texts: list[ProjectText]


class ProjectCoverage(BaseModel):
    """Over the whole record, not one list: what can and cannot be known."""

    projects: int = Field(description="Projects on an agenda or in a vote.")
    with_text: int
    named: int = Field(description="Projects with a text that names a submitter.")
    members_unnamed: int = Field(
        description="No text names anyone, but one says members submitted it."
    )
    not_stated: int = Field(description="Read, and none of the two above.")
    unmatched_signatures: int
    last_text: date | None
    last_agenda: date | None
    last_vote: date | None


class Projects(BaseModel):
    total: int
    outcomes: dict[str, int] = Field(
        description="All projects of this list or MP in this capacity, before the "
        "other filters, by outcome; not_recorded where there is none."
    )
    items: list[Project]
    coverage: ProjectCoverage


class MemberProjects(BaseModel):
    mp_id: int
    name: str
    nominated_by: str | None
    sole: int = Field(description="Projects this MP alone signed as a member.")
    joint: int = Field(description="Projects signed as a member with others.")
    revision_only: int = Field(
        description="Of sole and joint: signed only on a revision, not on the text "
        "first submitted, or that text is not loaded."
    )
    earlier_term: int = Field(
        description="Signed as a member but registered before this term; not in "
        "sole or joint."
    )
    office: int = Field(description="Signed as Speaker or deputy Speaker.")
    body: int = Field(description="Signed for a committee or another body.")


class MembersProjects(BaseModel):
    members: list[MemberProjects]
    coverage: ProjectCoverage


# The number in the title is the document's own. bill_number is the first number
# the title mentions, which may be another project's ("prie XVP-1231 (Nr. XVP-1320)"),
# and drops GR, the mark of a law returned by the President.
def number(title: str, fallback: str) -> str:
    return (
        rf"coalesce(substring({title} FROM "
        rf"'\(Nr\. (X[IV]*P-\d+(?:\(\d+\))?(?:GR)?)\)(?:; \w+)?$'), {fallback})"
    )


def project(expression: str) -> str:
    return rf"regexp_replace({expression}, '(\(\d+\))?(GR)?$', '')"


# Motions that settle a project, by the words the votes are published with. A motion
# to adopt a resolution without amendments or a returned law unchanged settles it
# only when carried: lost, another wording is put to the vote next. A protocol
# resolution ("protokolinis nutarimas") is about how to go on with a project, not it.
ADOPTS = r"^dėl ši(o|os) ((?!straipsn|protokol)\S+ )+priėmimo$"
ADOPTS_IF_CARRIED = (
    r"^dėl (pasiūlymo priimti )?ši(os|ą) (Seimo )?rezoliucij(os|ą)( priėmimo)? "
    r"be pataisų$|grąžint(ą|o) įstatym(ą|o) .*(pakeitimų|pataisomis.*)$"
)
RETURNS = r"grąžinti (šį projektą|šiuos projektus) iniciator\w+ tobulinti$"
REJECTS = r"atmesti (šį projektą|šiuos projektus)$|^už pasiūlymą (jį|juos|.*) ?atmesti$"
UPHOLDS_VETO = r"laikyti (šį )?įstatymą nepriimtu$"
STAGE_VOTE = r"^dėl pritarimo po (pateikimo|svarstymo)$|^po (pateikimo|svarstymo)$"

RECORD_SQL = f"""
WITH texts AS MATERIALIZED (
    SELECT d.id, {number("d.title", "d.metadata->>'bill_number'")} AS number,
           d.title, d.doc_date, d.source_url
    FROM documents d WHERE d.doc_type = 'bill' AND d.term_id = {TERM_ID}
), read_texts AS MATERIALIZED (
    SELECT t.*, {project("t.number")} AS project, s.statement, s.unnamed_role,
           -- as submitted, then each revision, then the law the President returned
           row_number() OVER (
               PARTITION BY {project("t.number")}
               ORDER BY t.number ~ 'GR$',
                        coalesce(substring(t.number FROM '\\((\\d+)\\)')::int, 1),
                        t.doc_date, t.id
           ) AS place
    FROM texts t LEFT JOIN bill_submissions s ON s.document_id = t.id
), agenda AS MATERIALIZED (
    SELECT a.id, {project(number("a.title", "a.bill_number"))} AS project, a.stage,
           (s.starts_at AT TIME ZONE 'Europe/Vilnius')::date AS day
    FROM agenda_items a JOIN sittings s ON s.id = a.sitting_id
    WHERE a.bill_number IS NOT NULL AND s.term_id = {TERM_ID}
      AND s.starts_at <= now()  -- planned is not yet done
), ballots AS MATERIALIZED (
    SELECT v.id, v.voted_at, v.result, v.formulation, v.has_individual_results,
           (v.voted_at AT TIME ZONE 'Europe/Vilnius')::date AS day,
           coalesce(a.project, {project(number("v.question", "v.bill_number"))})
               AS project,
           CASE v.result WHEN 'pritarta formuluotei A' THEN v.formulation_a
                         WHEN 'pritarta formuluotei B' THEN v.formulation_b
                         WHEN 'pritarta' THEN v.formulation END AS carried,
           coalesce(a.stage, CASE
               WHEN v.question ~ '; pateikimas$' OR v.formulation ~ 'po pateikimo$'
                   THEN 'Pateikimas'
               WHEN v.question ~ '; svarstymas$' OR v.formulation ~ 'po svarstymo$'
                   THEN 'Svarstymas'
               WHEN v.question ~ '; priėmimas$' OR v.formulation ~ '{ADOPTS}'
                   THEN 'Priėmimas' END) AS stage
    FROM votes v LEFT JOIN agenda a ON a.id = v.agenda_item_id
    WHERE v.term_id = {TERM_ID} AND (v.bill_number IS NOT NULL OR a.id IS NOT NULL)
), stages AS (
    SELECT project, stage, day FROM agenda WHERE stage IS NOT NULL
    UNION SELECT project, stage, day FROM ballots WHERE stage IS NOT NULL
), progress AS MATERIALIZED (
    SELECT DISTINCT ON (project) project, stage, day FROM stages
    ORDER BY project, day DESC, array_position(
        ARRAY['Priėmimas', 'Svarstymas', 'Pateikimas'], stage) NULLS LAST, stage
), decided AS (
    SELECT b.*, CASE
        WHEN formulation ~ '{ADOPTS}' THEN CASE result
            WHEN 'pritarta' THEN 'adopted'
            WHEN 'nepritarta' THEN 'not_adopted'
            WHEN 'sprendimas nepriimtas' THEN 'no_decision' END
        WHEN formulation ~ '{STAGE_VOTE}' AND result = 'nepritarta'
            THEN 'not_approved'
        WHEN carried ~ '{ADOPTS_IF_CARRIED}' THEN 'adopted'
        WHEN carried ~ '{UPHOLDS_VETO}' THEN 'veto_upheld'
        WHEN carried ~ '{RETURNS}' THEN 'returned'
        WHEN carried ~ '{REJECTS}' THEN 'rejected'
        END AS outcome
    FROM ballots b
), decision AS MATERIALIZED (
    -- The last vote that settled the project, unless the chamber took it up again.
    SELECT * FROM (
        SELECT DISTINCT ON (project) * FROM decided WHERE outcome IS NOT NULL
        ORDER BY project, voted_at DESC, id
    ) last
    WHERE NOT EXISTS (
        SELECT 1 FROM progress p WHERE p.project = last.project AND p.day > last.day
    )
), signatures AS MATERIALIZED (
    SELECT t.project, t.place, t.number, b.*, m.full_name, m.nominated_by
    FROM read_texts t JOIN bill_submitters b ON b.document_id = t.id
    LEFT JOIN mps m ON m.id = b.mp_id
)
"""

KIND = r"""
CASE WHEN title ~* '^Seimo rezoliucij' THEN 'political_resolution'
     WHEN title ~* '^Seimo (protokolinio )?nutarim' THEN 'resolution'
     WHEN title ~* 'pakeitimo|papildymo|netekusi\w+ galios' THEN 'amendment'
     ELSE 'law' END"""

LIST_SQL = (
    RECORD_SQL
    + f"""
, scope AS (
    SELECT DISTINCT project FROM signatures
    WHERE capacity = %(capacity)s AND NOT withdrawn
      AND (%(party)s::text IS NULL OR nominated_by = %(party)s)
      AND (%(mp)s::bigint IS NULL OR mp_id = %(mp)s)
), projects AS MATERIALIZED (
    SELECT project, regexp_replace(title, '\\s*\\(Nr\\. [^ ]+\\)$', '') AS title,
           {KIND} AS kind, project LIKE 'XIVP-%%' AS earlier_term,
           first_considered, outcome
    FROM (
        SELECT DISTINCT ON (t.project) t.project, t.title,
               min(t.doc_date) OVER (PARTITION BY t.project) AS first_considered
        FROM read_texts t JOIN scope USING (project)
        ORDER BY t.project, t.place DESC
    ) latest LEFT JOIN (SELECT project, outcome FROM decision) d USING (project)
), matching AS (
    SELECT * FROM projects
    WHERE (%(kind)s::text IS NULL OR kind = %(kind)s)
      AND (%(outcome)s::text IS NULL
           OR coalesce(outcome, 'not_recorded') = %(outcome)s)
      AND strpos(translate(lower(title || ' ' || project), 'ąčęėįšųūž', 'aceeisuuz'),
                 translate(lower(%(q)s), 'ąčęėįšųūž', 'aceeisuuz')) > 0
)
SELECT (SELECT count(*) FROM matching) AS total,
       (SELECT jsonb_object_agg(outcome, n) FROM (
            SELECT coalesce(outcome, 'not_recorded') AS outcome, count(*) AS n
            FROM projects GROUP BY 1) o) AS outcomes,
       (SELECT jsonb_agg(to_jsonb(item) ORDER BY first_considered DESC, project DESC)
        FROM (
            SELECT m.project, m.title, m.kind, m.earlier_term, m.first_considered,
                   (SELECT jsonb_build_object('stage', stage, 'day', day)
                    FROM progress p WHERE p.project = m.project) AS progress,
                   (SELECT jsonb_build_object('outcome', outcome, 'day', day,
                        'vote_id', id, 'motion', coalesce(formulation, carried),
                        'result', result, 'has_page', has_individual_results)
                    FROM decision d WHERE d.project = m.project) AS decision,
                   (SELECT jsonb_agg(jsonb_build_object(
                        'number', t.number, 'first_considered', t.doc_date,
                        'url', t.source_url, 'statement', t.statement,
                        'unnamed_role', t.unnamed_role,
                        'signers', coalesce((
                            SELECT jsonb_agg(jsonb_build_object(
                                'name', coalesce(s.full_name, s.printed),
                                'mp_id', s.mp_id, 'nominated_by', s.nominated_by,
                                'capacity', s.capacity, 'role', s.role,
                                'withdrawn', s.withdrawn) ORDER BY s.ordinal)
                            FROM signatures s WHERE s.document_id = t.id), '[]')
                        ) ORDER BY t.place)
                    FROM read_texts t WHERE t.project = m.project) AS texts
            FROM matching m ORDER BY m.first_considered DESC, m.project DESC
            LIMIT %(limit)s OFFSET %(offset)s
        ) item) AS items
"""
)

COVERAGE_SQL = (
    RECORD_SQL
    + """
, known AS (
    SELECT project, bool_or(statement = 'named') AS named,
           bool_or(statement = 'blank' AND unnamed_role ~* 'nar(iai|ys|ė)$')
               AS members,
           count(statement) > 0 AS was_read
    FROM read_texts GROUP BY project
)
SELECT (SELECT count(*) FROM (SELECT project FROM agenda UNION
        SELECT project FROM ballots UNION SELECT project FROM known) p) AS projects,
       (SELECT count(*) FROM known) AS with_text,
       (SELECT count(*) FROM known WHERE named) AS named,
       (SELECT count(*) FROM known WHERE NOT named AND members) AS members_unnamed,
       (SELECT count(*) FROM known WHERE was_read AND NOT named AND NOT
        coalesce(members, false)) AS not_stated,
       (SELECT count(*) FROM bill_submitters WHERE mp_id IS NULL
        AND printed IS NOT NULL) AS unmatched_signatures,
       (SELECT max(doc_date) FROM read_texts) AS last_text,
       (SELECT max(day) FROM agenda) AS last_agenda,
       (SELECT max(day) FROM ballots) AS last_vote
"""
)

MEMBERS_SQL = (
    RECORD_SQL
    + """
, own AS (  -- the first text of each project that the MP signed as a member
    SELECT DISTINCT ON (mp_id, project) mp_id, project, document_id, number,
           project LIKE 'XIVP-%%' AS earlier
    FROM signatures
    WHERE mp_id IS NOT NULL AND capacity = 'member' AND NOT withdrawn
    ORDER BY mp_id, project, place
), counted AS (
    SELECT o.*, (SELECT count(*) FROM bill_submitters b
                 WHERE b.document_id = o.document_id AND b.capacity = 'member'
                   AND NOT b.withdrawn) AS signers
    FROM own o
), by_member AS (
    SELECT mp_id, count(*) FILTER (WHERE NOT earlier AND signers = 1) AS sole,
           count(*) FILTER (WHERE NOT earlier AND signers > 1) AS joint,
           count(*) FILTER (WHERE NOT earlier AND number <> project) AS revision_only,
           count(*) FILTER (WHERE earlier) AS earlier_term
    FROM counted GROUP BY mp_id
), by_post AS (
    SELECT mp_id, count(DISTINCT project) FILTER (WHERE capacity = 'office') AS office,
           count(DISTINCT project) FILTER (WHERE capacity = 'body') AS body
    FROM signatures WHERE NOT withdrawn GROUP BY mp_id
)
SELECT m.id AS mp_id, m.full_name AS name, m.nominated_by,
       coalesce(sole, 0) AS sole, coalesce(joint, 0) AS joint,
       coalesce(revision_only, 0) AS revision_only,
       coalesce(earlier_term, 0) AS earlier_term,
       coalesce(office, 0) AS office, coalesce(body, 0) AS body
FROM mps m LEFT JOIN by_member b ON b.mp_id = m.id LEFT JOIN by_post p ON p.mp_id = m.id
WHERE m.term_id = %(term)s AND (%(party)s::text IS NULL OR m.nominated_by = %(party)s)
ORDER BY m.last_name, m.first_name
"""
)


def one(conn, sql: str, params: dict | None = None) -> dict:
    return conn.cursor(row_factory=dict_row).execute(sql, params).fetchone()


def router(connection) -> APIRouter:
    Conn = Annotated[psycopg.Connection, Depends(connection)]
    api = APIRouter(prefix="/api/projects")

    @api.get("")
    def get_projects(
        conn: Conn,
        party: Annotated[
            str | None, Query(description="A 2024 nominating list, as in the record.")
        ] = None,
        mp: int | None = None,
        capacity: Capacity = "member",
        kind: Kind | None = None,
        outcome: Outcome | Literal["not_recorded"] | None = None,
        q: Annotated[str, Query(max_length=200)] = "",
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
    ) -> Projects:
        """Projects an MP, or any MP nominated by a list, signed in one capacity,
        each once, the most recently considered first."""
        row = one(
            conn,
            LIST_SQL,
            {
                "party": party,
                "mp": mp,
                "capacity": capacity,
                "kind": kind,
                "outcome": outcome,
                "q": q.strip(),
                "limit": limit,
                "offset": offset,
            },
        )
        return Projects(
            total=row["total"],
            outcomes=row["outcomes"] or {},
            items=row["items"] or [],
            coverage=coverage(conn),
        )

    @api.get("/members")
    def get_members(conn: Conn, party: str | None = None) -> MembersProjects:
        """How many projects each MP signed. A zero means no loaded text names the
        MP, which is not proof of none: most texts name nobody (`coverage`)."""
        params = {"party": party, "term": TERM_ID}
        rows = conn.cursor(row_factory=dict_row).execute(MEMBERS_SQL, params).fetchall()
        return MembersProjects(members=rows, coverage=coverage(conn))

    return api


def coverage(conn) -> ProjectCoverage:
    return ProjectCoverage(**one(conn, COVERAGE_SQL))
