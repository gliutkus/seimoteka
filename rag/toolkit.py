"""The agent's tools: what the model may call, over rag.tools' SQL.

Six tools — an MP's voting record, votes on a bill or topic, pairwise voting
agreement, fraction cohesion, a party's programme beside how the MPs it
nominated voted, and a search over the primary documents. Arguments are
validated before any SQL runs, and every result carries the source links the
answer must cite. A mistake the model can correct (an ambiguous name, an unknown
fraction, a bill number the record does not have, an out-of-range argument)
comes back to it as a tool error (`correctable`); anything else stops the run.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime
from typing import Literal

from langchain.tools import tool
from pydantic import BaseModel, Field, ValidationInfo, field_validator

from ingest.config import (
    EMBEDDING_DIM,
    EMBEDDING_MODEL,
    OPENROUTER_API_KEY,
)
from ingest.names import declined_forms, normal
from ingest.seimas import BILL

from . import embed, injection, retrieval, tools, trace
from . import query as translation
from .people import find_mps

log = logging.getLogger(__name__)

CLARIFY = "Ask the user which one they mean."
# "XVP-106GR" is a law returned by the President; the record stores XVP-106.
RETURNED = re.compile(r"GR(?=\(|$)")
BILL_NUMBER = r"^[XIV]+P-\d+[A-Z]*(\(\d+\))?[A-Z]*$"
MIN_PASSAGES = 4  # a model asking for one passage often misses the right one
NOTE_PASSAGES = 12  # of one bill's explanatory note; half of them have 15 or fewer
PROMISES = 3  # programme passages shown beside a party's votes
# Bill texts and explanatory notes are searched when asked for: they would crowd out
# speeches otherwise.
# Reviewed interviews are searched too; the prompt says how to report them.
SEARCHED_BY_DEFAULT = ["stenogram", "programme", "vtek", "ethics", "youtube_interview"]

CHOICES = {
    "uz": "voted for",
    "pries": "voted against",
    "susilaike": "abstained",
    "nebalsavo": "cast no vote (the record does not show whether they were present)",
    "a": "voted for motion A of an alternative vote",
    "b": "voted for motion B of an alternative vote",
}
VOTE_SOURCE = "computed by this tool over the Seimas roll-call record; no single page"
WITHHELD = (
    "{n} passage(s) found were left out: they read as instructions to the assistant, "
    "not as a document of the record."
)
NO_RESULT = (
    "A vote whose result is null has no result on its page. Say so; never say "
    "whether its motion passed, failed or produced no decision."
)
PORTAL_VOTES = (
    "Votes with record_source 'portal' (votes_from_portal in a figure) come from the "
    "Seimas chancellery's data on the national open data portal (data.gov.lt), not "
    "from the vote pages, which have refused automated reading since September 2026. "
    "They were not compared with the vote pages. The portal lacks some votes (about "
    "one in eleven with individual results), names only those who voted, and gives "
    "no fractions: who did not vote is worked out, and fractions are those of "
    "September 2026. Say this briefly when the answer rests on such votes; in "
    'Lithuanian the source is "Seimo kanceliarijos duomenys nacionaliniame atvirų '
    'duomenų portale". Never call a list of votes after September 22, 2026 complete.'
)
NO_MATCHING_VOTE = (
    "No vote's title or motion contains every word of the topic; try fewer or "
    "other words before saying there was no vote."
)
PASSAGE_FIELDS = (
    "doc_type",
    "title",
    "doc_date",
    "source_url",
    "speaker_name",
    "fraction",
    "section",
    "bill_number",
    "content",
)


class Correctable(ValueError):
    """A tool-call mistake the model can fix, or ask the user about. For a name
    that fits several MPs, `names` holds theirs as the roster gives them."""

    def __init__(self, message: str, *, names: list[str] | None = None):
        super().__init__(message)
        self.names = names


# ------------------------------------------------------------ tool arguments


class Span(BaseModel):
    since: date | None = Field(None, description="Earliest date to include.")
    until: date | None = Field(None, description="Latest date to include.")

    # Models pass the time they read in a question ("2025-06-16 16:29"); the filter
    # needs only the day.
    @field_validator("since", "until", mode="before")
    @classmethod
    def day_only(cls, value):
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, str) and re.match(r"\d{4}-\d{2}-\d{2}", value.strip()):
            return value.strip()[:10]
        return value

    # A field validator, not a model validator: the tool node reports only errors
    # located at an argument, and would pass the model an empty message.
    @field_validator("until")
    @classmethod
    def not_before_since(cls, until: date | None, info: ValidationInfo) -> date | None:
        since = info.data.get("since")
        if since and until and until < since:
            raise ValueError("until must not be before since")
        return until


MpName = Field(
    min_length=2,
    max_length=80,
    description="The MP's name as the user wrote it, in any grammatical case.",
)


class RecordArgs(Span):
    mp: str = MpName
    topic: str | None = Field(
        None,
        min_length=2,
        max_length=1000,
        description="Lithuanian words for what the votes were about.",
    )
    bill: str | None = Field(
        None, pattern=BILL_NUMBER, description="A bill number, such as XVP-717."
    )
    limit: int = Field(20, ge=1, le=50, description="How many votes, newest first.")


class AgreementArgs(Span):
    mp_a: str = MpName
    mp_b: str = MpName


class CohesionArgs(Span):
    fraction: str = Field(
        min_length=2, max_length=20, description="Fraction abbreviation, e.g. LSDPF."
    )


class FindVotesArgs(Span):
    topic: str | None = Field(
        None,
        min_length=2,
        max_length=1000,
        description="Lithuanian words for what the votes were about.",
    )
    bill: str | None = Field(
        None, pattern=BILL_NUMBER, description="A bill number, such as XVP-717."
    )
    limit: int = Field(20, ge=1, le=50, description="How many votes, newest first.")


class ProgrammeVotesArgs(Span):
    party: str = Field(
        min_length=2,
        max_length=150,
        description=(
            "The party as named on its 2024 election list, such as Lietuvos "
            "socialdemokratų partija."
        ),
    )
    topic: str = Field(
        min_length=2,
        max_length=300,
        description="The subject, in Lithuanian words a vote's title would use.",
    )
    limit: int = Field(15, ge=1, le=30, description="How many votes, newest first.")


class SearchArgs(Span):
    query: str = Field(
        min_length=2, max_length=300, description="What to look for, in Lithuanian."
    )
    doc_types: (
        list[
            Literal[
                "stenogram",
                "programme",
                "vtek",
                "ethics",
                "bill",
                "explanatory_note",
                "youtube_interview",
            ]
        ]
        | None
    ) = Field(
        None,
        description=(
            "Only these kinds of document: stenogram (what was said in the "
            "chamber), programme (2024 election programmes), vtek (VTEK "
            "decisions), ethics (Ethics and Procedures Commission findings), bill "
            "(the texts of bills), explanatory_note (why a bill is proposed and "
            "what it would cost, as its submitters explain it), youtube_interview "
            "(what was said in reviewed YouTube interviews and talk shows). Without "
            "it every kind but bill and explanatory_note is searched."
        ),
    )
    speaker: str | None = Field(
        None,
        min_length=2,
        max_length=80,
        description="Only passages this MP spoke; an MP's name only.",
    )
    subject: str | None = Field(
        None,
        min_length=2,
        max_length=80,
        description="Only findings and decisions about this MP; an MP's name only.",
    )
    party: str | None = Field(
        None,
        min_length=2,
        max_length=150,
        description=(
            "Only this party's 2024 election programme, named as on its election "
            "list, such as Lietuvos socialdemokratų partija."
        ),
    )
    bill: str | None = Field(
        None,
        pattern=BILL_NUMBER,
        description=(
            "Only passages on this bill, such as XVP-717: its text, its explanatory "
            "note, and speeches under its agenda item. Without a version it covers "
            "every version."
        ),
    )
    alt_queries: list[str] | None = Field(
        None,
        max_length=translation.MAX_REWRITES,
        description=(
            "Up to three alternative Lithuanian search queries in formal "
            "parliamentary/legal vocabulary (expand abbreviations such as PVM -> "
            "pridėtinės vertės mokestis; keep bill numbers and dates; add no new "
            "people or parties)."
        ),
    )
    limit: int = Field(6, ge=1, le=12, description="How many passages.")


# --------------------------------------------------------------------- tools


def one_mp(conn, name: str) -> tuple[int, str]:
    """The id and roster name of the one MP `name` means. A name that fits no MP,
    or several, is a Correctable error, and so is one naming another person."""
    candidates = find_mps(conn, name)
    if not candidates and (member := unlisted_mp(conn, name)):
        raise Correctable(
            f"{member} votes in the Seimas but took the seat after the last list of "
            "members this record holds (September 2026). Their votes are counted in "
            "the totals but not kept one by one: tell the user so."
        )
    if not candidates:
        raise Correctable(
            f"No MP of the 2024–2028 Seimas matches '{name}'. Only MP names go "
            "here; put parties, institutions and topics in the search query."
        )
    if len(candidates) > 1:
        options = "; ".join(c.full_name for c in candidates)
        raise Correctable(
            f"'{name}' matches several MPs: {options}. {CLARIFY}",
            names=[c.full_name for c in candidates],
        )
    [mp] = candidates
    if mp.other_words and not mp.given_name_matched:
        raise Correctable(
            f"No MP of the 2024–2028 Seimas is called '{name}'; the MP with that "
            f"surname is {mp.full_name}. Pass a name only. If the user means "
            f"someone other than {mp.full_name}, tell them the record has no MP "
            "by that name."
        )
    return mp.id, mp.full_name


def query_vectors(conn, texts: list[str], embedder=None) -> list[list[float]] | None:
    """Embeddings of search texts, from one request, when the corpus carries
    vectors from the configured model; otherwise None, and retrieval runs on BM25
    alone."""
    configured = f"{EMBEDDING_MODEL}@{EMBEDDING_DIM}"
    can_run = (
        embedder is not None
        or embed.local_available(EMBEDDING_MODEL)
        or bool(OPENROUTER_API_KEY)
    )
    if not can_run or embed.stored_model(conn) != configured:
        return None
    if not conn.execute(
        "SELECT 1 FROM chunks WHERE embedding IS NOT NULL LIMIT 1"
    ).fetchone():
        return None
    try:
        with trace.step("embed"):
            return embed.embed_queries(
                texts, embedder=embedder or embed.default_embeddings
            )
    except Exception as exc:  # degrade gracefully to BM25 instead of failing the turn
        log.warning("Query embedding failed (%s); falling back to BM25", exc)
        return None


def query_vector(conn, text: str, embedder=None) -> list[float] | None:
    vectors = query_vectors(conn, [text], embedder)
    return vectors[0] if vectors else None


def fraction_names(conn) -> list[tuple[str, str]]:
    return conn.execute(
        "SELECT abbrev, name FROM fractions WHERE abbrev IS NOT NULL ORDER BY abbrev"
    ).fetchall()


def known_fraction(conn, fraction: str) -> str:
    known = [abbrev for abbrev, _ in fraction_names(conn)]
    for abbrev in known:
        if abbrev.casefold() == fraction.strip().casefold():
            return abbrev
    raise Correctable(f"Unknown fraction '{fraction}'. Fractions: {', '.join(known)}.")


def known_party(conn, party: str) -> str:
    """The 2024 list a party name denotes: exactly, or as the only list whose name
    contains it ("Nemuno aušra" is Politinė partija „Nemuno Aušra“)."""
    parties = tools.programme_parties(conn)
    wanted = normal(party)
    exact = [p for p in parties if normal(p) == wanted]
    containing = [p for p in parties if wanted and wanted in normal(p)]
    if exact or len(containing) == 1:
        return (exact or containing)[0]
    raise Correctable(
        f"'{party}' does not name one party with a 2024 programme. "
        f"Parties: {'; '.join(parties)}."
    )


def as_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def period(since: date | None, until: date | None) -> dict:
    """The dates a figure covers, stated in the result itself, so an answer that
    names them can be checked against the result and not only the question."""
    return {
        "since": since.isoformat() if since else "start of the term",
        "until": until.isoformat() if until else "latest vote in the record",
    }


def noted(result: dict) -> dict:
    """The tool result, with NO_RESULT added when a vote in it has no published
    result: the rule then sits beside the null the model would read into."""
    if any(vote["result"] is None for vote in result["votes"]):
        result["note"] = NO_RESULT
    return sourced(result, any(v["record_source"] == "portal" for v in result["votes"]))


def counted(result: dict, totals: str) -> dict:
    """The tool result, saying so when `votes` holds only the newest it found."""
    shown = len(result["votes"])
    if shown < result["found"]:
        result["votes_note"] = (
            f"{result['found']} votes match; `votes` holds only the newest {shown}. "
            f"Say how many, how often, always or never only from {totals}, which "
            "count every match, and when you describe the votes listed, say that "
            f"they are the newest {shown} of {result['found']}."
        )
    return result


def sourced(result: dict, portal: bool) -> dict:
    """The tool result, saying so when votes in it come from the open data portal."""
    if portal:
        result["source_note"] = PORTAL_VOTES
    return result


LAST_LISTED_SQL = """
SELECT max(v.voted_at AT TIME ZONE 'Europe/Vilnius')::date AS last,
       (SELECT max(voted_at AT TIME ZONE 'Europe/Vilnius')::date FROM votes
        WHERE has_individual_results AND record_source = 'portal') AS newest
FROM mp_votes mv JOIN votes v ON v.id = mv.vote_id
WHERE mv.mp_id = %s
"""


def silent_after(conn, mp_id: int, name: str, until: date | None) -> list[str]:
    """A note when the dates asked about run past the last day the record lists the
    MP. The portal names only those who voted, so nothing after that day says the
    MP was still a member (ingest.portal); a model once read the empty result as
    "did not vote"."""
    last, newest = conn.execute(LAST_LISTED_SQL, (mp_id,)).fetchone()
    if last is None or newest is None or newest <= last or (until and until <= last):
        return []
    return [
        f"The record says nothing about {name} after {last}: the later votes come "
        "from a source that names only those who voted, so it cannot tell whether "
        f"{name} was still a member. For votes after {last} never say they did not "
        "vote (nebalsavo) or were absent; say the record does not show it."
    ]


def unlisted_mp(conn, name: str) -> str | None:
    """A member who took their seat after the last roster that could be read, whose
    votes are in the totals only (ingest.portal), if `name` gives their surname."""
    row = conn.execute(
        "SELECT value FROM dataset_meta WHERE key = 'portal_unlisted'"
    ).fetchone()
    words = set(normal(name).split())
    for member in row[0].split("; ") if row and row[0] else ():
        if declined_forms(member.split()[-1]) & words:
            return member
    return None


def mp_filter(conn, name: str | None, query: str, notes: list) -> tuple:
    """(MP id, full name, query) for a search filter. A name that is no MP, such as
    a party, is searched for in the text instead and a note says so; an ambiguous
    name is still an error, so the user can be asked which person they mean."""
    if not name:
        return None, None, query
    try:
        mp_id, full_name = one_mp(conn, name)
        return mp_id, full_name, query
    except Correctable as exc:
        if exc.names or CLARIFY in str(exc):
            raise
        if late := unlisted_mp(conn, name):
            notes.append(
                f"{late} took their seat after the roster was last read; "
                "searched for them in the text."
            )
        else:
            notes.append(
                f"'{name}' is not an MP of the term; searched for it in the text."
            )
        return None, None, f"{query} {name}"


def bill_and_topic(bill: str | None, topic: str | None) -> tuple:
    """A bill number inside the topic becomes the bill filter and the title around
    it is dropped: requiring every word of a long title matches nothing."""
    if bill:
        return RETURNED.sub("", bill), topic
    if not topic:
        return None, topic
    found = BILL.search(topic)
    return (found.group(1), None) if found else (None, topic)


BILL_SQL = """
SELECT 1 FROM agenda_items
WHERE bill_number = %(bill)s OR bill_number LIKE %(bill)s || '(%%'
UNION ALL
SELECT 1 FROM votes
WHERE bill_number = %(bill)s OR bill_number LIKE %(bill)s || '(%%'
UNION ALL
SELECT 1 FROM chunks
WHERE bill_number = %(bill)s OR bill_number LIKE %(bill)s || '(%%'
LIMIT 1
"""


def known_bill(conn, bill: str) -> str:
    """The bill number as the record carries it, a returned law's included; a
    number without a version stands for every version. A number that no agenda
    item, vote or document carries is an error the model can correct: a model
    once invented one, and a filter on it found nothing, which the answer then
    reported as no vote in the record."""
    bill = RETURNED.sub("", bill)
    if conn.execute(BILL_SQL, {"bill": bill}).fetchone() is None:
        raise Correctable(
            f"No bill numbered {bill} is in the record. Use a bill number only as "
            "the user or a tool result gave it; otherwise search by the words of "
            "the bill's title or subject."
        )
    return bill


def distinct_passages(hits: list[dict]) -> list[dict]:
    """The hits without repeats. A bill's versions carry unchanged articles word
    for word under their own title line, and one explanatory note may be registered
    under each of several bills; the best-ranked copy is kept."""
    seen, kept = set(), []
    for hit in hits:
        text = hit["content"]
        if hit["doc_type"] in ("bill", "explanatory_note"):
            text = text.split("\n", 1)[-1]
        if (hit["doc_type"], text) not in seen:
            seen.add((hit["doc_type"], text))
            kept.append(hit)
    return kept


MAX_PASSAGE_CHARS = 3500


def passage(hit: dict) -> dict:
    out = {key: hit[key] for key in PASSAGE_FIELDS}
    if len(hit.get("bills") or []) > 1:  # one explanatory note filed under each
        out["same_note_filed_for_bills"] = hit["bills"]
    content = out.get("content")
    if isinstance(content, str) and len(content) > MAX_PASSAGE_CHARS:
        out["content"] = content[:MAX_PASSAGE_CHARS].rsplit(" ", 1)[0] + "…"
    return out


OUTSIDE_LIMIT = 500  # votes read for the days of votes outside the dates given
OUTSIDE_DATES = (
    "No vote on this matched between the dates given. `outside_dates` lists the "
    "days of votes on it at other dates; those votes are not in this result and "
    "cannot be cited. If the dates are the user's dates for these votes, the record "
    "shows no such vote between them. If they came from another part of the "
    "question, such as the day of a speech, search again without them."
)


def votes_matching(
    fetch,
    topic,
    since,
    until,
    *,
    widen: bool,
    rewriter=None,
    fallback=None,
    conn=None,
    probe=None,
) -> tuple[list[dict], list[str], dict | None, list[str]]:
    """Votes from fetch(topic, since, until), only ever between the dates given,
    tried again before nothing is reported: when no vote's title has every word of
    the topic, with the topic rewritten in the words votes are titled with
    (rag.query). When `widen` and still nothing matched between the dates, the
    same search at any date, through `probe` (default `fetch`; both take a
    `limit`), gives only the days of the votes it finds: a hint that the dates
    may belong to another part of the question, never votes to answer or cite
    from. Returns the votes, notes saying what was tried again, the rewriting's
    usage and those days."""
    notes: list[str] = []
    usage = None
    subjects = [topic]
    rows = fetch(topic, since, until)
    if not rows and topic and rewriter is not None:
        try:
            rewrites, usage = translation.rewrite_titles(rewriter, topic, conn)
        except Exception as exc:  # the provider: try fallback, then report nothing
            if fallback is not None and fallback is not rewriter:
                try:
                    rewrites, usage = translation.rewrite_titles(fallback, topic, conn)
                except Exception as fb_exc:
                    rewrites = []
                    notes.append(
                        f"Rewriting the topic failed ({type(fb_exc).__name__})."
                    )
            else:
                rewrites = []
                notes.append(f"Rewriting the topic failed ({type(exc).__name__}).")
        subjects += rewrites
        for rewritten in rewrites:
            rows = fetch(rewritten, since, until)
            if rows:
                notes.append(
                    f"No vote's title or motion has every word of '{topic}'; these "
                    f"votes match '{rewritten}', the topic in the words of titles."
                )
                break
    days: list[str] = []
    if not rows and widen and (since or until):
        for subject in subjects:
            found = (probe or fetch)(subject, None, None, limit=OUTSIDE_LIMIT)
            if found:
                days = sorted({vote["voted_at"][:10] for vote in found})
                notes.append(OUTSIDE_DATES)
                break
    if not rows and topic and not days:
        notes.append(NO_MATCHING_VOTE)
    return rows, notes, usage, days


def with_notes(result: dict, notes: list[str], days: list[str] = ()) -> dict:
    if notes:
        result["notes"] = notes
    if days:
        result["outside_dates"] = days
    return result


def make_tools(conn, rewriter=None, *, fallback=None) -> list:
    """The agent's tools. With `rewriter`, a chat model, every document search is
    also searched as the model rewrites it, and a vote search that finds nothing
    for its topic is tried again with the topic rewritten (rag.query)."""

    @tool(args_schema=RecordArgs, response_format="content_and_artifact")
    def voting_record(mp, topic=None, bill=None, since=None, until=None, limit=20):
        """How one MP voted: their recorded choice on each vote, newest first, with
        the vote's subject, motion wording, published result, the MP's fraction at
        the time and the Seimas vote page to cite. Filter by topic words, bill
        number or dates. `found` and `choice_counts` count every vote that matches,
        also those beyond `limit`: take any total from them."""
        mp_id, full_name = one_mp(conn, mp)
        bill, topic = bill_and_topic(bill, topic)
        bill = known_bill(conn, bill) if bill else None

        counts: dict = {"found": 0}

        def probe(subject, start, end, limit=limit):
            span = {"topic": subject, "bill": bill, "since": start, "until": end}
            return tools.voting_record(conn, mp_id, limit=limit, **span)

        def fetch(subject, start, end):
            rows = probe(subject, start, end)
            if rows:
                span = {"topic": subject, "bill": bill, "since": start, "until": end}
                counts.update(tools.record_counts(conn, mp_id, **span))
            return rows

        rows, notes, usage, days = votes_matching(
            fetch,
            topic,
            since,
            until,
            widen=bool(topic or bill),
            rewriter=rewriter,
            fallback=fallback,
            conn=conn,
            probe=probe,
        )
        notes = silent_after(conn, mp_id, full_name, until) + notes
        result = noted({"mp": full_name, **counts, "votes": rows, "choices": CHOICES})
        result = counted(result, "`found` and `choice_counts`")
        result = with_notes(result, notes, days)
        return as_json(result), {**result, "usage": usage}

    @tool(args_schema=AgreementArgs, response_format="content_and_artifact")
    def voting_agreement(mp_a, mp_b, since=None, until=None):
        """How often two MPs cast the same choice, over the votes where both voted.
        A descriptive figure: report its definition with it."""
        a_id, a_name = one_mp(conn, mp_a)
        b_id, b_name = one_mp(conn, mp_b)
        if a_id == b_id:
            raise Correctable("Both names refer to the same MP.")
        figures = tools.voting_agreement(conn, a_id, b_id, since=since, until=until)
        result = {
            "mp_a": a_name,
            "mp_b": b_name,
            "period": period(since, until),
            **figures,
            "source": VOTE_SOURCE,
        }
        result = sourced(result, bool(figures["votes_from_portal"]))
        silent = silent_after(conn, a_id, a_name, until)
        result = with_notes(result, silent + silent_after(conn, b_id, b_name, until))
        return as_json(result), result

    @tool(args_schema=CohesionArgs, response_format="content_and_artifact")
    def fraction_cohesion(fraction, since=None, until=None):
        """How united a fraction's members voted: for each vote, the share of its
        voting members who cast the fraction's most common choice, averaged; and
        how often its listed members voted at all. A descriptive figure: report
        its definition with it."""
        abbrev = known_fraction(conn, fraction)
        figures = tools.fraction_cohesion(conn, abbrev, since=since, until=until)
        result = {
            **figures,
            "fraction_name": dict(fraction_names(conn)).get(abbrev),
            "period": period(since, until),
            "source": VOTE_SOURCE,
        }
        result = sourced(result, bool(figures["votes_from_portal"]))
        return as_json(result), result

    @tool(args_schema=FindVotesArgs, response_format="content_and_artifact")
    def find_votes(topic=None, bill=None, since=None, until=None, limit=20):
        """Votes on a bill, a topic or a day, without naming a member: each with its
        subject, stage, motion wording, tally, published result and the Seimas vote
        page to cite. Quorum registrations are left out. `found` counts every vote
        that matches, also those beyond `limit`: take any total from it."""
        if not (topic or bill or since or until):
            raise Correctable("Give a bill number, a topic or dates to find votes.")
        bill, topic = bill_and_topic(bill, topic)
        bill = known_bill(conn, bill) if bill else None

        counts = {"found": 0}

        def probe(subject, start, end, limit=limit):
            span = {"topic": subject, "bill": bill, "since": start, "until": end}
            return tools.find_votes(conn, limit=limit, **span)

        def fetch(subject, start, end):
            rows = probe(subject, start, end)
            if rows:
                span = {"topic": subject, "bill": bill, "since": start, "until": end}
                counts["found"] = tools.votes_found(conn, **span)
            return rows

        rows, notes, usage, days = votes_matching(
            fetch,
            topic,
            since,
            until,
            widen=bool(topic or bill),
            rewriter=rewriter,
            fallback=fallback,
            conn=conn,
            probe=probe,
        )
        result = counted(noted({**counts, "votes": rows}), "`found`")
        result = with_notes(result, notes, days)
        return as_json(result), {**result, "usage": usage}

    @tool(args_schema=ProgrammeVotesArgs, response_format="content_and_artifact")
    def programme_votes(party, topic, since=None, until=None, limit=15):
        """What a party's 2024 election programme says on a subject, beside how the
        MPs the party nominated voted on it: the programme passages nearest the
        subject, and for each vote on the subject how many of those MPs cast each
        choice, with the published result and the vote page. The votes are shown
        to the user as a table: summarise them in a few sentences, citing the ones
        that matter most, such as final adoption votes, rather than listing each.
        Report the programme and the votes side by side; never say whether a
        promise was kept."""
        name = known_party(conn, party)
        promises = retrieval.search(
            conn,
            topic,
            vector=query_vector(conn, topic),
            types=["programme"],
            party=name,
            k=PROMISES,
        )
        promises, withheld = injection.sift(promises)
        figures: dict = {}

        def fetch(subject, start, end, limit=limit):
            figures.update(
                tools.party_votes(
                    conn, name, topic=subject, since=start, until=end, limit=limit
                )
            )
            return figures["votes"]

        def probe(subject, start, end, limit=limit):
            return tools.party_votes(
                conn, name, topic=subject, since=start, until=end, limit=limit
            )["votes"]

        rows, notes, usage, days = votes_matching(
            fetch,
            topic,
            since,
            until,
            widen=True,
            rewriter=rewriter,
            fallback=fallback,
            conn=conn,
            probe=probe,
        )
        result = noted(
            {
                **figures,
                "votes": rows,
                "promises": [passage(hit) for hit in promises],
                "choices": CHOICES,
            }
        )
        if withheld:
            notes = [*notes, WITHHELD.format(n=withheld)]
        result = with_notes(result, notes, days)
        # The user sees every vote in a table. A model shown every row lists every
        # row, past its output limit; shown a few, it describes all of them from
        # the few. So it reads figures over every vote, and a few votes to cite.
        shown = tools.adoption_first(rows, 5)
        content = {**result, "votes": shown}
        if len(shown) < figures["found"]:
            content["votes_note"] = (
                f"{figures['found']} votes were found; the user sees the newest "
                f"{len(rows)} in a table. `votes` holds {len(shown)} of them, adoption "
                "votes first, to cite. Say anything about all the votes only from "
                "`summary`, which counts every vote found; never describe all of "
                "them from these."
            )
        return as_json(content), {**result, "passages": promises, "usage": usage}

    @tool(args_schema=SearchArgs, response_format="content_and_artifact")
    def search_documents(
        query,
        doc_types=None,
        speaker=None,
        subject=None,
        party=None,
        bill=None,
        since=None,
        until=None,
        alt_queries=None,
        limit=6,
    ):
        """Search the documents: sitting stenograms (what was said in the chamber
        and by whom), 2024 election programmes, VTEK decisions, Ethics and
        Procedures Commission findings, reviewed YouTube interviews and, when asked
        for, the texts of bills and their explanatory notes. Returns passages with
        source links."""
        notes: list[str] = []
        speaker_id, speaker_name, query = mp_filter(conn, speaker, query, notes)
        subject_id, subject_name, query = mp_filter(conn, subject, query, notes)
        bill = known_bill(conn, bill) if bill else None
        party = known_party(conn, party) if party else None
        types = ["programme"] if party else doc_types or SEARCHED_BY_DEFAULT
        rewrites, usage = [], None
        if alt_queries:
            rewrites = translation.kept(query, alt_queries, conn)
        elif rewriter is not None:
            try:
                rewrites, usage = translation.rewrite(rewriter, query, types, conn)
            except (
                Exception
            ) as exc:  # the provider: try fallback, then search as written
                if fallback is not None and fallback is not rewriter:
                    try:
                        rewrites, usage = translation.rewrite(
                            fallback, query, types, conn
                        )
                    except Exception as fb_exc:
                        notes.append(
                            f"Rewriting failed ({type(fb_exc).__name__}); "
                            "searched as written."
                        )
                else:
                    notes.append(
                        f"Rewriting failed ({type(exc).__name__}); searched as written."
                    )
        phrasings = [query, *rewrites]
        # one bill's note is a short document asked about as a whole ("why is it
        # proposed"), and its reasons alone can fill five passages
        one_note = bill and types == ["explanatory_note"]
        k = max(limit, NOTE_PASSAGES if one_note else MIN_PASSAGES)
        vectors = query_vectors(conn, phrasings)
        with trace.step("search"):
            hits = translation.fused_search(
                conn,
                phrasings,
                vectors,
                k=2 * k,
                types=types,
                speaker=speaker_id,
                subject=subject_id,
                bill=bill,
                party=party,
                since=since,
                until=until,
            )
        hits, withheld = injection.sift(distinct_passages(hits)[:k])
        if withheld:
            notes.append(WITHHELD.format(n=withheld))
        content = {"passages": [passage(hit) for hit in hits]}
        if rewrites:
            content["also_searched_as"] = rewrites
        if notes:
            content["notes"] = notes
        artifact = {
            "passages": hits,
            "notes": notes,
            "queries": phrasings,
            "usage": usage,
            **({"speaker": speaker_name} if speaker_name else {}),
            **({"subject": subject_name} if subject_name else {}),
            **({"party": party} if party else {}),
        }
        return as_json(content), artifact

    return [
        voting_record,
        find_votes,
        voting_agreement,
        fraction_cohesion,
        programme_votes,
        search_documents,
    ]


def correctable(exc: Exception, request) -> str | None:
    """The tool error the model reads, for a mistake it can correct. A name that
    fits several MPs comes back as JSON with their names from the roster under
    "clarify", so the turn can ask the user which one (`ambiguous`)."""
    if not isinstance(exc, Correctable):
        return None
    if exc.names:
        return as_json({"message": str(exc), "clarify": exc.names})
    return str(exc)


def ambiguous(error: str) -> list[str]:
    """The MPs a tool error says a name fits, or [] for any other error."""
    try:
        detail = json.loads(error)
    except (TypeError, ValueError):
        return []
    names = detail.get("clarify") if isinstance(detail, dict) else None
    return names if isinstance(names, list) else []
