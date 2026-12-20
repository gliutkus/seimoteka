"""The record behind the vote page and the MP pages: one vote with every member's
choice, and an MP's card and profile. All SQL, the same for every MP and every
fraction, and every figure states its definition (the web app shows it).

Speeches made while chairing the sitting (a passage that starts with
"PIRMININKAS" or "PIRMININKĖ", with or without the chair's name) are
procedure, not statements, so they are left out of an MP's recent speeches; the
rule is the same for whoever chairs.
"""

from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable

from psycopg.rows import dict_row

from rag import tools

VOTE_SQL = """
SELECT v.id, to_char(v.voted_at AT TIME ZONE 'Europe/Vilnius', 'YYYY-MM-DD HH24:MI')
           AS voted_at,
       coalesce(v.question, al.title, v.formulation) AS subject,
       v.formulation, v.kind, v.formulation_a, v.formulation_b, v.bill_number,
       ai.stage, v.result, v.total_for, v.total_against, v.total_abstain,
       v.total_voted, v.total_members, v.record_source,
       v.page_url AS source
FROM votes v
LEFT JOIN agenda_items ai ON ai.id = v.agenda_item_id
LEFT JOIN agenda_lines al ON al.id = v.agenda_line_id
WHERE v.id = %s AND v.has_individual_results
"""

MEMBERS_SQL = """
SELECT m.id AS mp_id, m.full_name AS name, mv.fraction_abbrev AS fraction,
       mv.choice, m.nominated_by
FROM mp_votes mv JOIN mps m ON m.id = mv.mp_id
WHERE mv.vote_id = %s
ORDER BY m.last_name, m.first_name
"""

EXPLANATION_SQL = """
SELECT content, to_char(created_at AT TIME ZONE 'Europe/Vilnius', 'YYYY-MM-DD')
           AS written_at,
       reviewed_at IS NOT NULL AS reviewed
FROM vote_explanations WHERE vote_id = %s
"""

ROSTER_SQL = """
SELECT m.id AS mp_id, m.full_name AS name,
       (SELECT f.abbrev FROM mp_fractions mf JOIN fractions f ON f.id = mf.fraction_id
        WHERE mf.mp_id = m.id AND mf.date_to IS NULL
        ORDER BY mf.date_from DESC LIMIT 1) AS fraction
FROM mps m
WHERE m.date_to IS NULL OR m.date_to >= current_date
ORDER BY m.last_name, m.first_name
"""

PERSON_SQL = """
SELECT m.id AS mp_id, m.full_name AS name, m.nominated_by, m.elected_via,
       m.constituency, m.constituency_no, m.terms_served, m.date_from, m.date_to,
       m.source_url,
       (SELECT f.abbrev FROM mp_fractions mf JOIN fractions f ON f.id = mf.fraction_id
        WHERE mf.mp_id = m.id AND mf.date_to IS NULL
        ORDER BY mf.date_from DESC LIMIT 1) AS fraction,
       (SELECT f.name FROM mp_fractions mf JOIN fractions f ON f.id = mf.fraction_id
        WHERE mf.mp_id = m.id AND mf.date_to IS NULL
        ORDER BY mf.date_from DESC LIMIT 1) AS fraction_name
FROM mps m WHERE m.id = %s
"""

POSITIONS_SQL = """
SELECT body_name AS body, role, date_from
FROM mp_positions
WHERE mp_id = %s AND date_to IS NULL
ORDER BY body_name
"""

# How often the MP cast the same choice as the most common choice of the other
# voting members of their own fraction (at the time of each vote). Votes where
# fewer than two others voted, or the others' most common choice is tied, have
# no such choice and are not counted.
OWN_FRACTION_SQL = """
WITH mine AS (
    SELECT vote_id, choice, fraction_abbrev FROM mp_votes WHERE mp_id = %(mp)s
), counts AS (
    SELECT mv.vote_id, mv.choice, count(*) AS n
    FROM mine m JOIN mp_votes mv
      ON mv.vote_id = m.vote_id AND mv.fraction_abbrev = m.fraction_abbrev
    WHERE m.choice <> 'nebalsavo' AND mv.mp_id <> %(mp)s
      AND mv.choice <> 'nebalsavo'
    GROUP BY 1, 2
), per AS (
    SELECT vote_id, sum(n) AS voted, max(n) AS top FROM counts GROUP BY 1
), tops AS (
    SELECT c.vote_id, min(c.choice) AS majority, count(*) AS tied
    FROM counts c JOIN per p USING (vote_id)
    WHERE c.n = p.top AND p.voted >= 2
    GROUP BY 1
)
SELECT (SELECT count(*) FROM mine) AS listed,
       (SELECT count(*) FROM mine WHERE choice <> 'nebalsavo') AS voted,
       count(*) FILTER (WHERE t.tied = 1) AS compared,
       count(*) FILTER (WHERE t.tied = 1 AND m.choice = t.majority) AS same
FROM tops t JOIN mine m USING (vote_id)
"""

# The same comparison with every fraction: the most common choice of that
# fraction's other voting members at each vote the MP voted in.
EACH_FRACTION_SQL = """
WITH mine AS (
    SELECT vote_id, choice FROM mp_votes
    WHERE mp_id = %(mp)s AND choice <> 'nebalsavo'
), counts AS (
    SELECT mv.vote_id, mv.fraction_abbrev AS fraction, mv.choice, count(*) AS n
    FROM mp_votes mv JOIN mine USING (vote_id)
    WHERE mv.mp_id <> %(mp)s AND mv.choice <> 'nebalsavo'
      AND mv.fraction_abbrev IS NOT NULL
    GROUP BY 1, 2, 3
), per AS (
    SELECT vote_id, fraction, sum(n) AS voted, max(n) AS top
    FROM counts GROUP BY 1, 2
), tops AS (
    SELECT c.vote_id, c.fraction, min(c.choice) AS majority, count(*) AS tied
    FROM counts c JOIN per p USING (vote_id, fraction)
    WHERE c.n = p.top AND p.voted >= 2
    GROUP BY 1, 2
)
SELECT t.fraction, f.name AS fraction_name, count(*) AS compared,
       count(*) FILTER (WHERE m.choice = t.majority) AS same
FROM tops t JOIN mine m USING (vote_id)
LEFT JOIN fractions f ON f.abbrev = t.fraction
WHERE t.tied = 1
GROUP BY t.fraction, f.name
ORDER BY t.fraction
"""

# One passage per agenda item (or interview), newest first.
SPEECHES_SQL = """
SELECT * FROM (
    SELECT DISTINCT ON (c.document_id, c.section)
           c.doc_date, c.section, d.title, c.content, c.source_url,
           coalesce(
               c.section_at,
               c.doc_date::timestamp AT TIME ZONE 'Europe/Vilnius'
           ) AS at
    FROM chunks c JOIN documents d ON d.id = c.document_id
    WHERE c.speaker_mp_id = %(mp)s AND c.doc_type = %(kind)s
      AND c.content !~ '^PIRMININK(AS|Ė)\\M'
    ORDER BY c.document_id, c.section, c.ordinal
) one_each
ORDER BY at DESC, doc_date DESC
LIMIT %(limit)s
"""

FINDINGS_SQL = """
SELECT d.doc_type, d.title, d.doc_date, d.source_url
FROM document_subjects s JOIN documents d ON d.id = s.document_id
WHERE s.mp_id = %s
ORDER BY d.doc_date DESC NULLS LAST, d.title
"""

OWN_FRACTION_METHOD = {
    "lt": "Kaip dažnai Seimo narys balsavo taip pat, kaip dažniausiai balsavo kiti "
    "balsavę jo frakcijos nariai (frakcija – ta, kuriai jis priklausė balsavimo "
    "metu). Neskaičiuojami balsavimai, kuriuose jis nebalsavo, kuriuose balsavo "
    "mažiau nei du kiti frakcijos nariai arba jų dažniausias pasirinkimas "
    "nevienareikšmis. Dalyvavimas: kokioje dalyje balsavimų, kuriuose jis "
    "įrašytas, jis balsavo.",
    "en": "How often the MP cast the same choice as the most common choice of the "
    "other voting members of their fraction at the time. Votes the MP did not vote "
    "in, votes where fewer than two others voted, and votes where the others' most "
    "common choice was tied are not counted. Participation: the share of the votes "
    "listing the MP in which they voted.",
}
EACH_FRACTION_METHOD = {
    "lt": "Kiekvienai frakcijai: kaip dažnai Seimo narys balsavo taip pat, kaip "
    "dažniausiai balsavo kiti balsavę tos frakcijos nariai, tuose balsavimuose, "
    "kuriuose jis balsavo. Taisyklės tos pačios kaip aukščiau. Tai aprašo "
    "balsavimus, o ne pažiūras.",
    "en": "For each fraction: how often the MP cast the same choice as the most "
    "common choice of that fraction's other voting members, in the votes the MP "
    "voted in. The same rules as above. It describes votes, not views.",
}


def dicts(conn, sql: str, params=()) -> list[dict]:
    return conn.cursor(row_factory=dict_row).execute(sql, params).fetchall()


def vote(conn, vote_id: int) -> dict | None:
    """One vote with every listed member's choice, each fraction's tally and the
    plain-language explanation, where one is written."""
    found = dicts(conn, VOTE_SQL, (vote_id,))
    if not found:
        return None
    members = dicts(conn, MEMBERS_SQL, (vote_id,))
    tally: dict[str, dict[str, int]] = {}
    for m in members:
        counts = tally.setdefault(m["fraction"] or "", {})
        counts[m["choice"]] = counts.get(m["choice"], 0) + 1
    fractions = [
        {"fraction": name or None, "listed": sum(c.values()), "choices": c}
        for name, c in tally.items()
    ]
    # By size, then by name: an order that says nothing about where a fraction
    # stands politically.
    fractions.sort(key=lambda f: (-f["listed"], f["fraction"] or "~"))
    written = dicts(conn, EXPLANATION_SQL, (vote_id,))
    explanation = {**written[0].pop("content"), **written[0]} if written else None
    return {
        **found[0],
        "members": members,
        "fractions": fractions,
        "explanation": explanation,
    }


def roster(conn) -> list[dict]:
    """Current MPs with their current fraction, for linking names."""
    return dicts(conn, ROSTER_SQL)


class Cache:
    """Figures that take SQL a while: the last `size` asked for, each kept `seconds`.
    Asked for by several requests at once, they are worked out once. A failure is
    not kept, and whoever waited for it tries for themselves."""

    def __init__(self, size: int, seconds: float, clock=time.monotonic):
        self.size, self.seconds, self.clock = size, seconds, clock
        self.kept: OrderedDict[tuple, tuple[float, object]] = OrderedDict()
        self.lock = threading.Lock()
        self.working: dict[tuple, threading.Lock] = {}

    def _find(self, key) -> tuple | None:
        with self.lock:
            entry = self.kept.get(key)
            if entry is None or self.clock() - entry[0] >= self.seconds:
                return None
            self.kept.move_to_end(key)
            return entry

    def get(self, key, work: Callable[[], object]):
        if entry := self._find(key):
            return entry[1]
        with self.lock:
            turn = self.working.setdefault(key, threading.Lock())
        with turn:
            try:
                if entry := self._find(key):
                    return entry[1]
                value = work()
                with self.lock:
                    self.kept[key] = (self.clock(), value)
                    self.kept.move_to_end(key)
                    while len(self.kept) > self.size:
                        self.kept.popitem(last=False)
                return value
            finally:
                with self.lock:
                    self.working.pop(key, None)


# (schema, votes loaded, newest vote, ...) -> rows. New votes change the key. A
# correction to an old vote does not, so figures are also worked out again after
# CACHE_SECONDS.
CACHE_SECONDS = 600
_OWN_FRACTION = Cache(1000, CACHE_SECONDS)
_EACH_FRACTION = Cache(1000, CACHE_SECONDS)


def _votes_state(conn) -> tuple:
    return conn.execute(
        "SELECT current_schema(), count(*), min(id), max(voted_at) FROM votes"
    ).fetchone()


def own_fraction(conn, mp_id: int) -> dict:
    key = (*_votes_state(conn), mp_id)
    row = _OWN_FRACTION.get(
        key, lambda: dicts(conn, OWN_FRACTION_SQL, {"mp": mp_id})[0]
    )
    return {
        **row,
        "with_fraction": round(row["same"] / row["compared"], 3)
        if row["compared"]
        else None,
        "participation": round(row["voted"] / row["listed"], 3)
        if row["listed"]
        else None,
        "method": OWN_FRACTION_METHOD,
    }


def each_fraction(conn, mp_id: int) -> list[dict]:
    """Agreement with each fraction. About a second of SQL, so it is kept
    for a while."""
    key = (*_votes_state(conn), mp_id)
    rows = _EACH_FRACTION.get(
        key, lambda: dicts(conn, EACH_FRACTION_SQL, {"mp": mp_id})
    )
    return [
        {**row, "share": round(row["same"] / row["compared"], 3)}
        for row in rows
        if row["compared"]
    ]


def speeches(conn, mp_id: int, kind: str, limit: int) -> list[dict]:
    rows = dicts(conn, SPEECHES_SQL, {"mp": mp_id, "kind": kind, "limit": limit})
    return [
        {
            "date": r["doc_date"],
            "title": r["title"],
            "section": r["section"],
            "excerpt": excerpt(r["content"]),
            "source": r["source_url"],
        }
        for r in rows
    ]


# "R. BUDBERGYTĖ (LSDPF). " opening a stenogram passage, and "[0:25:44–0:26:05]
# Algirdas Sysas: " opening an interview line: who speaks, which the page shows.
SPEAKER = re.compile(
    r"^(?:[A-ZĄČĘĖĮŠŲŪŽ][A-ZĄČĘĖĮŠŲŪŽ.\- ]{1,40}(?: \([^)]{1,40}\))?\. "
    r"|\[[0-9:–-]+\] [^:]{1,60}: )"
)


def excerpt(content: str, limit: int = 400) -> str:
    """The words spoken: an interview passage starts with a line naming the
    interview, which the title already shows, and each passage with its
    speaker."""
    lines = content.split("\n")
    if lines and lines[0].startswith("Interviu,") and len(lines) > 1:
        content = "\n".join(lines[1:])
    content = SPEAKER.sub("", " ".join(content.split()), count=1)
    return content if len(content) <= limit else content[:limit].rsplit(" ", 1)[0] + "…"


def named_votes(conn, mp_id: int, limit: int) -> list[dict]:
    """The MP's newest votes that the record names a subject for. The newest
    day's votes can lack one until their pages are read, and would fill a short
    list with rows that say nothing; they stay on each vote's own page."""
    rows = tools.voting_record(conn, mp_id, limit=limit + 60)
    return [v for v in rows if v["subject"]][:limit]


def card(conn, mp_id: int) -> dict | None:
    """What a hover card shows: who they are, two figures, recent votes and
    recent speeches."""
    person = dicts(conn, PERSON_SQL, (mp_id,))
    if not person:
        return None
    return {
        **person[0],
        "figures": own_fraction(conn, mp_id),
        "votes": named_votes(conn, mp_id, 3),
        "speeches": speeches(conn, mp_id, "stenogram", 2),
        "interviews": speeches(conn, mp_id, "youtube_interview", 1),
    }


def profile(conn, mp_id: int) -> dict | None:
    """Everything the profile page shows."""
    person = dicts(conn, PERSON_SQL, (mp_id,))
    if not person:
        return None
    return {
        **person[0],
        "positions": dicts(conn, POSITIONS_SQL, (mp_id,)),
        "figures": own_fraction(conn, mp_id),
        "fractions": each_fraction(conn, mp_id),
        "fractions_method": EACH_FRACTION_METHOD,
        "votes": named_votes(conn, mp_id, 15),
        "speeches": speeches(conn, mp_id, "stenogram", 8),
        "interviews": speeches(conn, mp_id, "youtube_interview", 5),
        "findings": dicts(conn, FINDINGS_SQL, (mp_id,)),
    }
