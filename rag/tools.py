"""Deterministic, SQL-backed tools over the vote record.

    uv run python -m rag.tools record Žemaitaitis --topic "pridėtinės vertės"
    uv run python -m rag.tools agreement Kasčiūnas Žemaitaitis
    uv run python -m rag.tools cohesion NAF --since 2025-01-01

Every tool works the same way for every MP and fraction, and every figure
states its definition. Only votes with individual results count: quorum
registrations carry none. "nebalsavo" means the member did not vote; the record
does not say whether they were present, so no tool treats it as absence. In an
alternative vote the choices are 'a' and 'b', for motions A and B.
"""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import psycopg

from ingest.config import DATABASE_URL

from .people import find_mps

VILNIUS = ZoneInfo("Europe/Vilnius")


def _date_bounds(
    since: date | None, until: date | None
) -> tuple[datetime | None, datetime | None]:
    """Convert inclusive Vilnius calendar dates to sargable UTC/timestamptz bounds
    so PostgreSQL can use the votes_voted_at index."""
    since_ts = (
        datetime(since.year, since.month, since.day, tzinfo=VILNIUS)
        if since is not None
        else None
    )
    if until is not None:
        next_day = until + timedelta(days=1)
        until_ts = datetime(next_day.year, next_day.month, next_day.day, tzinfo=VILNIUS)
    else:
        until_ts = None
    return since_ts, until_ts


def _filters(
    topic: str | None, bill: str | None, since: date | None, until: date | None
) -> dict:
    since_ts, until_ts = _date_bounds(since, until)
    return {"topic": topic, "bill": bill, "since_ts": since_ts, "until_ts": until_ts}


DATES = """
  AND (%(since_ts)s::timestamptz IS NULL OR v.voted_at >= %(since_ts)s)
  AND (%(until_ts)s::timestamptz IS NULL OR v.voted_at < %(until_ts)s)
"""

# A bill number without a version stands for every version, as in document search
# (rag.retrieval): votes on XVP-436 are mostly on XVP-436(2).
BILL = """AND (%(bill)s::text IS NULL OR v.bill_number = %(bill)s
       OR (strpos(%(bill)s, '(') = 0 AND v.bill_number LIKE %(bill)s || '(%%'))"""

TOPIC_FTS = """to_tsvector('lithuanian',
         concat_ws(' ', v.question, v.formulation, al.title, ai.title))
       @@ websearch_to_tsquery('lithuanian', %(topic)s)"""

RECORD_FROM = f"""FROM mp_votes mv
JOIN votes v ON v.id = mv.vote_id
LEFT JOIN agenda_items ai ON ai.id = v.agenda_item_id
LEFT JOIN agenda_lines al ON al.id = v.agenda_line_id
WHERE mv.mp_id = %(mp)s {DATES}
  {BILL}
  AND (%(topic)s::text IS NULL OR {TOPIC_FTS})
"""

RECORD_SQL = f"""
SELECT v.id AS vote_id,
       to_char(v.voted_at AT TIME ZONE 'Europe/Vilnius', 'YYYY-MM-DD HH24:MI')
           AS voted_at,
       coalesce(v.question, al.title, v.formulation) AS subject,
       v.formulation, v.kind, v.formulation_a, v.formulation_b,
       v.bill_number, ai.stage, v.result,
       mv.choice, mv.fraction_abbrev AS fraction_then, v.record_source,
       v.page_url AS source
{RECORD_FROM}ORDER BY v.voted_at DESC
LIMIT %(limit)s
"""

# Over every vote RECORD_SQL would find without its limit.
RECORD_COUNTS_SQL = f"""
SELECT count(*) AS found,
       count(*) FILTER (WHERE mv.choice = 'uz') AS uz,
       count(*) FILTER (WHERE mv.choice = 'pries') AS pries,
       count(*) FILTER (WHERE mv.choice = 'susilaike') AS susilaike,
       count(*) FILTER (WHERE mv.choice = 'a') AS a,
       count(*) FILTER (WHERE mv.choice = 'b') AS b,
       count(*) FILTER (WHERE mv.choice = 'nebalsavo') AS nebalsavo
{RECORD_FROM}"""

AGREEMENT_SQL = f"""
WITH pairs AS (
    SELECT a.vote_id, a.choice AS a_choice, b.choice AS b_choice, v.record_source
    FROM mp_votes a
    JOIN mp_votes b ON b.vote_id = a.vote_id AND b.mp_id = %(b)s
    JOIN votes v ON v.id = a.vote_id
    WHERE a.mp_id = %(a)s {DATES}
)
SELECT count(*) AS votes_listing_both,
       count(*) FILTER (WHERE a_choice <> 'nebalsavo' AND b_choice <> 'nebalsavo')
           AS both_voted,
       count(*) FILTER (WHERE a_choice <> 'nebalsavo' AND a_choice = b_choice)
           AS same_choice,
       count(*) FILTER (WHERE a_choice <> 'nebalsavo' AND b_choice <> 'nebalsavo'
                          AND a_choice <> b_choice) AS different_choice,
       count(*) FILTER (WHERE (a_choice = 'nebalsavo') <> (b_choice = 'nebalsavo'))
           AS only_one_voted,
       count(*) FILTER (WHERE record_source = 'portal') AS votes_from_portal
FROM pairs
"""

COHESION_SQL = f"""
WITH rows AS (
    SELECT mv.vote_id, mv.choice, v.record_source
    FROM mp_votes mv JOIN votes v ON v.id = mv.vote_id
    WHERE mv.fraction_abbrev = %(fraction)s {DATES}
), per_vote AS (
    SELECT vote_id, min(record_source) AS record_source,
           count(*) AS listed,
           count(*) FILTER (WHERE choice <> 'nebalsavo') AS voted,
           greatest(count(*) FILTER (WHERE choice = 'uz'),
                    count(*) FILTER (WHERE choice = 'pries'),
                    count(*) FILTER (WHERE choice = 'susilaike'),
                    count(*) FILTER (WHERE choice = 'a'),
                    count(*) FILTER (WHERE choice = 'b')) AS majority
    FROM rows GROUP BY vote_id
)
SELECT count(*) AS votes,
       count(*) FILTER (WHERE voted >= 2) AS votes_with_two_or_more_voting,
       round(avg(majority::numeric / voted) FILTER (WHERE voted >= 2), 3)
           AS cohesion,
       count(*) FILTER (WHERE voted >= 2 AND majority = voted) AS unanimous,
       round(sum(voted)::numeric / nullif(sum(listed), 0), 3) AS participation,
       count(*) FILTER (WHERE record_source = 'portal') AS votes_from_portal
FROM per_vote
"""


def rows_of(cursor) -> list[dict]:
    names = [d.name for d in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor]


def plain(value):
    return float(value) if isinstance(value, Decimal) else value


def voting_record(
    conn,
    mp_id: int,
    *,
    topic: str | None = None,
    bill: str | None = None,
    since: date | None = None,
    until: date | None = None,
    limit: int = 20,
) -> list[dict]:
    """An MP's recorded choices, newest first, each with the vote's source page."""
    params = {"mp": mp_id, "limit": limit, **_filters(topic, bill, since, until)}
    return rows_of(conn.execute(RECORD_SQL, params))


def record_counts(
    conn,
    mp_id: int,
    *,
    topic: str | None = None,
    bill: str | None = None,
    since: date | None = None,
    until: date | None = None,
) -> dict:
    """How many votes voting_record finds without a limit, and how many of each
    choice the MP made in them."""
    params = {"mp": mp_id, **_filters(topic, bill, since, until)}
    [counts] = rows_of(conn.execute(RECORD_COUNTS_SQL, params))
    return {"found": counts.pop("found"), "choice_counts": counts}


def voting_agreement(
    conn, mp_a: int, mp_b: int, *, since: date | None = None, until: date | None = None
) -> dict:
    """How often two MPs cast the same choice, over votes where both voted."""
    since_ts, until_ts = _date_bounds(since, until)
    params = {"a": mp_a, "b": mp_b, "since_ts": since_ts, "until_ts": until_ts}
    result = rows_of(conn.execute(AGREEMENT_SQL, params))[0]
    both = result["both_voted"]
    result["agreement"] = round(result["same_choice"] / both, 3) if both else None
    result["method"] = (
        "Share of votes, among those where both MPs cast a choice (už, prieš, "
        "susilaikė, or motion A or B in an alternative vote), in which they cast the "
        "same one. Votes where either did not vote are counted separately and "
        "excluded from the share. Votes listing both are all the votes whose roll "
        "lists both MPs, whether or not either of them voted."
    )
    return result


def fraction_cohesion(
    conn, fraction: str, *, since: date | None = None, until: date | None = None
) -> dict:
    """How united a fraction's voting members were, by the label at each vote."""
    since_ts, until_ts = _date_bounds(since, until)
    params = {"fraction": fraction, "since_ts": since_ts, "until_ts": until_ts}
    row = rows_of(conn.execute(COHESION_SQL, params))[0]
    result = {key: plain(value) for key, value in row.items()}
    result["fraction"] = fraction
    result["method"] = (
        "For each vote, the share of the fraction's members who voted and cast the "
        "fraction's most common choice, averaged over votes where at least two of "
        "its members voted. Membership is the fraction printed on the Seimas vote "
        "page at the time of the vote; a member the page lists under two fractions, "
        "on the day they switched, is counted in neither. Participation is the "
        "share of listed members who voted."
    )
    # The same definition in the answers' language. The most common choice is
    # not always a majority (40 % for, 35 % against, 25 % abstaining), so the
    # wording says so instead of leaving the model to paraphrase it as one.
    result["method_lt"] = (
        "Vieningumas: kiekviename balsavime skaičiuojama, kokia dalis balsavusių "
        "frakcijos narių pasirinko tą patį, ką dažniausiai rinkosi frakcijos nariai "
        "(tai nebūtinai dauguma), ir ši dalis suvidurkinama per balsavimus, kuriuose "
        "balsavo bent du frakcijos nariai. Dalyvavimas: kokia dalis balsavimo "
        "puslapyje šiai frakcijai priskirtų narių balsavo."
    )
    return result


FIND_VOTES_FROM = f"""FROM votes v
LEFT JOIN agenda_items ai ON ai.id = v.agenda_item_id
LEFT JOIN agenda_lines al ON al.id = v.agenda_line_id
WHERE v.has_individual_results {DATES}
  {BILL}
  AND (%(topic)s::text IS NULL OR {TOPIC_FTS})
"""

FIND_VOTES_SQL = f"""
SELECT v.id AS vote_id,
       to_char(v.voted_at AT TIME ZONE 'Europe/Vilnius', 'YYYY-MM-DD HH24:MI')
           AS voted_at,
       coalesce(v.question, al.title, v.formulation) AS subject,
       v.formulation, v.kind, v.formulation_a, v.formulation_b,
       v.bill_number, ai.stage, v.result, v.total_for, v.total_against,
       v.total_abstain, v.total_voted, v.total_members, v.record_source,
       v.page_url AS source
{FIND_VOTES_FROM}ORDER BY v.voted_at DESC, v.id
LIMIT %(limit)s
"""


def find_votes(
    conn,
    *,
    topic: str | None = None,
    bill: str | None = None,
    since: date | None = None,
    until: date | None = None,
    limit: int = 20,
) -> list[dict]:
    """Votes with individual results by bill, topic or dates, newest first, each
    with its tally, published result and vote page."""
    params = {"limit": limit, **_filters(topic, bill, since, until)}
    return rows_of(conn.execute(FIND_VOTES_SQL, params))


def votes_found(
    conn,
    *,
    topic: str | None = None,
    bill: str | None = None,
    since: date | None = None,
    until: date | None = None,
) -> int:
    """How many votes find_votes finds without a limit."""
    params = _filters(topic, bill, since, until)
    return conn.execute(f"SELECT count(*) {FIND_VOTES_FROM}", params).fetchone()[0]


PARTY_VOTES_SQL = f"""
WITH matching_votes AS (
    SELECT v.id, v.voted_at, v.question, v.formulation, v.kind,
           v.formulation_a, v.formulation_b, v.bill_number, v.result,
           v.page_url, v.record_source, ai.id AS ai_id, ai.stage, al.id AS al_id,
           al.title AS al_title
    FROM votes v
    LEFT JOIN agenda_items ai ON ai.id = v.agenda_item_id
    LEFT JOIN agenda_lines al ON al.id = v.agenda_line_id
    WHERE v.has_individual_results {DATES}
      AND {TOPIC_FTS}
)
SELECT v.id AS vote_id,
       to_char(v.voted_at AT TIME ZONE 'Europe/Vilnius', 'YYYY-MM-DD HH24:MI')
           AS voted_at,
       coalesce(v.question, v.al_title, v.formulation) AS subject,
       v.formulation, v.kind, v.formulation_a, v.formulation_b,
       v.bill_number, v.stage, v.result,
       count(*) AS listed,
       count(*) FILTER (WHERE mv.choice = 'uz') AS uz,
       count(*) FILTER (WHERE mv.choice = 'pries') AS pries,
       count(*) FILTER (WHERE mv.choice = 'susilaike') AS susilaike,
       count(*) FILTER (WHERE mv.choice = 'a') AS a,
       count(*) FILTER (WHERE mv.choice = 'b') AS b,
       count(*) FILTER (WHERE mv.choice = 'nebalsavo') AS nebalsavo,
       v.record_source, v.page_url AS source
FROM matching_votes v
JOIN mp_votes mv ON mv.vote_id = v.id
JOIN mps m ON m.id = mv.mp_id
WHERE m.nominated_by = %(party)s
GROUP BY v.id, v.voted_at, v.question, v.al_title, v.formulation, v.kind,
         v.formulation_a, v.formulation_b, v.bill_number, v.stage, v.result,
         v.record_source, v.page_url
ORDER BY v.voted_at DESC, v.id
LIMIT %(limit)s
"""

PARTY_VOTES_METHOD = (
    "For each vote with individual results whose question or motion matches the "
    "subject: how many of the MPs the party nominated in the 2024 election the roll "
    "lists, and what each of them cast, whichever fraction they sat in at the time. "
    "It describes those MPs' votes, not a party position, and it does not say "
    "whether any promise was kept."
)


def programme_parties(conn) -> list[str]:
    """The parties whose 2024 election programme is loaded, by list name."""
    return [
        party
        for (party,) in conn.execute(
            "SELECT DISTINCT section FROM chunks "
            "WHERE doc_type = 'programme' AND section IS NOT NULL ORDER BY 1"
        )
    ]


def party_votes(
    conn,
    party: str,
    *,
    topic: str,
    since: date | None = None,
    until: date | None = None,
    limit: int = 15,
) -> dict:
    """How the MPs a party nominated voted on a subject: the newest `limit` votes
    one by one, how many votes were found, and figures over all of them."""
    since_ts, until_ts = _date_bounds(since, until)
    params = {
        "party": party,
        "topic": topic,
        "since_ts": since_ts,
        "until_ts": until_ts,
        "limit": None,  # every vote, so the figures count them all
    }
    votes = rows_of(conn.execute(PARTY_VOTES_SQL, params))
    nominated = conn.execute(
        "SELECT count(*) FROM mps WHERE nominated_by = %s", (party,)
    ).fetchone()[0]
    return {
        "party": party,
        "mps_nominated": nominated,
        "found": len(votes),
        "votes": votes[:limit],
        "summary": vote_summary(votes),
        "method": PARTY_VOTES_METHOD,
    }


CAST = ("uz", "pries", "susilaike", "a", "b")
SUMMARY_DEFINITION = (
    "Counted over every vote found, not only the votes listed. most_cast: for each "
    "choice, the number of votes in which it was the choice most of the party's "
    "MPs who voted cast; tied, the votes in which two choices were cast equally "
    "often. most_cast_no_vote: the votes in which more of the party's listed MPs "
    "cast no vote than voted; each of these is also counted in most_cast, by the "
    "choice of those who did vote. adoption_votes: the final adoption votes."
)


def adopts(vote: dict) -> bool:
    """Whether a vote is a final adoption vote: its motion reads "dėl šio įstatymo
    priėmimo" (or nutarimo, kodekso ...)."""
    motion = vote["formulation"] or ""
    return motion.startswith("dėl šio ") and motion.endswith(" priėmimo")


def adoption_first(votes: list[dict], n: int) -> list[dict]:
    """At most n of the votes: final adoption votes first, then the rest, each
    group in the order given."""
    return ([v for v in votes if adopts(v)] + [v for v in votes if not adopts(v)])[:n]


def vote_summary(votes: list[dict]) -> dict:
    """Figures over every party vote found (party_votes rows), so that a statement
    about all of them rests on all of them rather than on the few an answer cites."""
    most_cast = dict.fromkeys((*CAST, "tied"), 0)
    no_vote = 0
    for vote in votes:
        (second, _), (first, choice) = sorted((vote[c], c) for c in CAST)[-2:]
        if first:
            most_cast[choice if first > second else "tied"] += 1
        no_vote += vote["nebalsavo"] > vote["listed"] - vote["nebalsavo"]
    return {
        "votes": len(votes),
        "adoption_votes": sum(1 for vote in votes if adopts(vote)),
        "most_cast": most_cast,
        "most_cast_no_vote": no_vote,
        "definition": SUMMARY_DEFINITION,
    }


def resolve(conn, name: str) -> int:
    candidates = find_mps(conn, name)
    if len(candidates) != 1:
        options = ", ".join(c.full_name for c in candidates) or "none"
        raise SystemExit(f"'{name}' does not identify one MP (candidates: {options})")
    return candidates[0].id


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("tool", choices=["record", "agreement", "cohesion"])
    ap.add_argument("subjects", nargs="+", help="MP names or a fraction abbreviation")
    ap.add_argument("--topic")
    ap.add_argument("--bill")
    ap.add_argument("--since", type=date.fromisoformat)
    ap.add_argument("--until", type=date.fromisoformat)
    ap.add_argument("--limit", type=int, default=10)
    args = ap.parse_args(argv)
    span = {"since": args.since, "until": args.until}
    with psycopg.connect(DATABASE_URL) as conn:
        if args.tool == "record":
            mp_id = resolve(conn, args.subjects[0])
            out = voting_record(
                conn, mp_id, topic=args.topic, bill=args.bill, limit=args.limit, **span
            )
        elif args.tool == "agreement":
            a, b = (resolve(conn, name) for name in args.subjects[:2])
            out = voting_agreement(conn, a, b, **span)
        else:
            out = fraction_cohesion(conn, args.subjects[0], **span)
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
