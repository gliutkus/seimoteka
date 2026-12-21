"""Statistics for the operator: which pages people open, where they come from and
go, how long they stay, and what they ask.

Counted without following anyone. The page says only what kind of page it is,
which page of this site, other site or tagged link it was opened from, and how long it
was visible; nothing ties two views together, so there are no visitor counts and no
paths longer than one step. What people do on a page is only a number for the day
(api/counters.py). No cookie is used and no IP address stored. Browsers that ask not
to be tracked send nothing (web/src/track.ts), except a rating someone gives an answer.

Only an address in ADMIN_EMAILS sees the result (api/accounts.py).
"""

import re
from datetime import date, datetime, timedelta
from typing import Annotated, Literal, get_args
from uuid import UUID

import psycopg
from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, field_validator, model_validator

from ingest.config import CHAT_FALLBACK_MODEL

from . import accounts, counters, limits

Page = Literal[
    "home",
    "chat",
    "answer",
    "vote",
    "mp",
    "parties",
    "party",
    "interviews",
    "interview",
    "about",
]
HOST = r"^[a-z0-9.-]{1,100}$"
BOTS = re.compile(r"bot|crawl|spider|headless|preview", re.I)
VIEWS_PER_HOUR = 600
views = limits.Window(VIEWS_PER_HOUR)
seconds_by_address = limits.Window(VIEWS_PER_HOUR * 2)
happenings = limits.Window(VIEWS_PER_HOUR)
ratings = limits.Window(60)

# What a page may count. Fixed, so that nobody can fill the table with names.
HAPPENINGS = {
    "action": {
        "example_asked",
        "source_opened",
        "source_read",
        "downloaded",
        "answer_link",
        "language_lt",
        "language_en",
        "filtered",
        "tab_promises",
        "tab_votes",
        "tab_differences",
        "tab_members",
        "tab_mandates",
        "tab_projects",
    },
    "signin": {"opened", "opened_used_up"},
    # An error's text can hold what someone typed, so only its page is counted.
    "error": {f"browser:{page}" for page in get_args(Page)},
    # Seconds until a page had loaded.
    "load": {"under_1", "1_to_2.5", "2.5_to_4", "over_4"},
}


class View(BaseModel):
    id: UUID
    page: Page | Literal["out"]
    item: str | None = Field(None, pattern=r"^[\w.-]{1,100}$")
    from_page: Page | None = None
    source: str | None = Field(None, pattern=HOST)
    phone: bool = False
    campaign: str | None = Field(None, pattern=r"^[a-z0-9_.-]{1,40}$")

    @field_validator("item")
    @classmethod
    def an_id_the_record_could_have(cls, item: str | None) -> str | None:
        """A longer number than a bigint holds is no vote's and no MP's."""
        if item and re.fullmatch(r"-?[0-9]{19,}", item):
            raise ValueError("not an id")
        return item


class Seconds(BaseModel):
    seconds: int = Field(ge=0)


class Happening(BaseModel):
    kind: Literal["action", "signin", "error", "load"]
    name: str = Field(max_length=40)

    @model_validator(mode="after")
    def one_we_count(self):
        if self.name not in HAPPENINGS[self.kind]:
            raise ValueError("not something that is counted")
        return self


class Rating(BaseModel):
    useful: bool
    reason: Literal["wrong", "incomplete", "off_topic", "unclear"] | None = None


class Totals(BaseModel):
    views: int
    arrivals: int = Field(description="Views not opened from this site.")
    phone_views: int
    questions: int
    cost_usd: float
    failed: int
    accounts: int
    new_accounts: int
    free_browsers: int = Field(description="Browsers that asked without an account.")
    free_used_up: int = Field(description="Those that used every free question.")
    useful: int
    not_useful: int


class Before(BaseModel):
    """The same number of days before the period, to compare with."""

    views: int
    arrivals: int
    questions: int
    failed: int
    cost_usd: float


class Day(BaseModel):
    day: date
    views: int
    questions: int
    failed: int
    cost_usd: float
    median_ms: int | None = Field(description="Of the turns that called a model.")
    accounts: int = Field(description="New ones that still exist.")


class Hour(BaseModel):
    weekday: int = Field(description="1 is Monday.")
    hour: int = Field(description="In Vilnius.")
    views: int
    questions: int


class Budget(BaseModel):
    spent_usd: float = Field(description="In the last 24 hours.")
    limit_usd: float = Field(description="0: no limit.")


class Searches(BaseModel):
    """Questions that searched the documents, and those where it went badly."""

    questions: int
    nothing_found: int
    words_only: int = Field(description="Search by meaning did not work.")


class DocumentRow(BaseModel):
    doc_type: str
    title: str | None
    url: str
    count: int = Field(description="Questions whose search returned it.")


class ModelRow(BaseModel):
    model: str
    fallback: bool
    calls: int
    failed: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


class Counted(BaseModel):
    kind: str
    name: str
    count: int


class RatedDown(BaseModel):
    turn_id: UUID
    rated_at: datetime
    question: str
    reason: str | None


class Freshness(BaseModel):
    last_vote: date | None
    last_stenogram: date | None
    passages: int
    not_embedded: int = Field(description="Passages search by meaning misses.")
    indexed_at: datetime | None = Field(description="Word statistics rebuilt.")


class PageRow(BaseModel):
    page: str
    views: int
    seconds: int | None = Field(description="Median visible time.")


class Step(BaseModel):
    from_page: str
    page: str
    count: int


class Count(BaseModel):
    name: str
    count: int


class ItemRow(BaseModel):
    page: str
    item: str
    name: str | None
    count: int


class StepRow(BaseModel):
    """What one kind of step took: a model call by its purpose, a tool, a check."""

    step: str
    count: int
    median_ms: int
    p95_ms: int
    failed: int
    cost_usd: float


class Question(BaseModel):
    asked_at: datetime
    status: str | None
    error: str | None
    question: str
    tools: list[str]
    cost_usd: float | None
    seconds: float | None


class Stats(BaseModel):
    totals: Totals
    before: Before
    days: list[Day]
    hours: list[Hour]
    budget: Budget
    lengths: list[Count] = Field(
        description="Conversations by how many questions they had: 1, 2, 3-5, 6+."
    )
    searches: Searches
    documents: list[DocumentRow]
    models: list[ModelRow]
    counted: list[Counted] = Field(
        description="What was only counted (api/counters.py): limits' refusals, "
        "buttons used, steps of signing in, errors and loading times."
    )
    campaigns: list[Count]
    rated_down: list[RatedDown]
    freshness: Freshness
    pages: list[PageRow]
    steps: list[Step]
    sources: list[Count]
    links_out: list[Count]
    items: list[ItemRow]
    kinds: list[Count] = Field(
        description="Questions by the tools or the screen that answered them; a "
        "question that used two tools counts under both."
    )
    endings: list[Count] = Field(
        description="Turns by how they ended (rag.turnlog); before 20 December 2026 "
        "this was not recorded."
    )
    turn_ms: list[int] = Field(
        description="Median and 95th percentile of a turn that called a model; "
        "empty with none."
    )
    timings: list[StepRow]
    questions: list[Question]


SINCE = "now() - make_interval(days => %(days)s)"
TOTALS = f"""
    SELECT (SELECT count(*) FROM users) AS accounts,
        (SELECT count(*) FROM users WHERE created_at > {SINCE}) AS new_accounts,
        (SELECT count(*) FROM visitors WHERE last_at > {SINCE}) AS free_browsers,
        (SELECT count(*) FROM visitors WHERE last_at > {SINCE}
            AND questions >= %(free)s AND %(free)s > 0) AS free_used_up"""
NEW_ACCOUNTS = f"""
    SELECT (created_at AT TIME ZONE 'Europe/Vilnius')::date AS day, count(*)
    FROM users WHERE created_at > {SINCE} GROUP BY 1"""
HOURS = f"""
    SELECT extract(isodow FROM at)::int AS weekday, extract(hour FROM at)::int AS hour,
        count(*) FILTER (WHERE seen) AS views,
        count(*) FILTER (WHERE NOT seen) AS questions
    FROM (SELECT viewed_at AT TIME ZONE 'Europe/Vilnius' AS at, true AS seen
            FROM page_views WHERE viewed_at > {SINCE} AND page <> 'out'
        UNION ALL SELECT asked_at AT TIME ZONE 'Europe/Vilnius', false
            FROM conversation_turns WHERE asked_at > {SINCE}) t
    GROUP BY 1, 2 ORDER BY 1, 2"""
LENGTHS = f"""
    SELECT CASE WHEN n < 3 THEN n::text WHEN n < 6 THEN '3-5' ELSE '6+' END AS name,
        count(*)
    FROM (SELECT count(*) AS n FROM conversation_turns WHERE asked_at > {SINCE}
        GROUP BY conversation_id) c
    GROUP BY 1 ORDER BY 1"""
SEARCHES = f"""
    SELECT count(*) AS questions,
        count(*) FILTER (WHERE cardinality(chunk_ids) = 0) AS nothing_found,
        count(*) FILTER (WHERE retrieval_mode = 'bm25') AS words_only
    FROM query_log WHERE asked_at > {SINCE}
        AND 'search_documents' = ANY(tools_called)"""
DOCUMENTS = f"""
    SELECT d.doc_type, left(d.title, 160) AS title, d.source_url AS url,
        count(DISTINCT q.id)
    FROM query_log q CROSS JOIN LATERAL unnest(q.chunk_ids) AS used(chunk_id)
    JOIN chunks c ON c.id = used.chunk_id JOIN documents d ON d.id = c.document_id
    WHERE q.asked_at > {SINCE}
    GROUP BY d.id ORDER BY count DESC, d.id LIMIT 20"""
MODELS = f"""
    SELECT s->>'model' AS model, s->>'model' = %(fallback)s AS fallback,
        count(*) AS calls, count(*) FILTER (WHERE s ? 'error') AS failed,
        coalesce(sum((s->>'input_tokens')::bigint), 0)::bigint AS input_tokens,
        coalesce(sum((s->>'output_tokens')::bigint), 0)::bigint AS output_tokens,
        coalesce(sum((s->>'cost_usd')::float), 0) AS cost_usd
    FROM query_log, jsonb_array_elements(steps) s
    WHERE asked_at > {SINCE} AND s->>'model' IS NOT NULL
    GROUP BY 1, 2 ORDER BY calls DESC, 1"""
COUNTED = f"""
    SELECT kind, name, sum(n)::bigint AS count FROM counters
    WHERE kind <> 'daily' AND day > {counters.TODAY} - %(days)s::int
    GROUP BY kind, name ORDER BY kind, count DESC, name"""
CAMPAIGNS = f"""
    SELECT campaign AS name, count(*) FROM page_views
    WHERE viewed_at > {SINCE} AND campaign IS NOT NULL
    GROUP BY 1 ORDER BY count DESC, name LIMIT 20"""
RATED_DOWN = f"""
    SELECT f.turn_id, f.rated_at, t.question, f.reason
    FROM answer_feedback f JOIN conversation_turns t ON t.id = f.turn_id
    WHERE NOT f.useful AND f.rated_at > {SINCE} ORDER BY f.rated_at DESC LIMIT 50"""
FRESHNESS = """
    SELECT (SELECT max(voted_at AT TIME ZONE 'Europe/Vilnius')::date FROM votes)
            AS last_vote,
        (SELECT max(doc_date) FROM documents WHERE doc_type = 'stenogram')
            AS last_stenogram,
        count(*) AS passages, count(*) FILTER (WHERE embedding IS NULL) AS not_embedded,
        (SELECT refreshed_at FROM corpus_stats) AS indexed_at
    FROM chunks"""
# A view whose page never reported a time (a crash, a blocked beacon) is left out
# of the median, not counted as zero seconds.
PAGES = f"""
    SELECT page, count(*) AS views, round(percentile_cont(0.5) WITHIN GROUP
        (ORDER BY seconds) FILTER (WHERE seconds > 0))::int AS seconds
    FROM page_views WHERE viewed_at > {SINCE} AND page <> 'out'
    GROUP BY page ORDER BY views DESC, page"""
STEPS = f"""
    SELECT from_page, page, count(*) FROM page_views
    WHERE viewed_at > {SINCE} AND page <> 'out' AND from_page IS NOT NULL
    GROUP BY from_page, page ORDER BY count DESC, from_page, page LIMIT 20"""
SOURCES = f"""
    SELECT coalesce(source, '') AS name, count(*) FROM page_views
    WHERE viewed_at > {SINCE} AND page <> 'out' AND from_page IS NULL
    GROUP BY name ORDER BY count DESC, name LIMIT 20"""
LINKS_OUT = f"""
    SELECT item AS name, count(*) FROM page_views
    WHERE viewed_at > {SINCE} AND page = 'out' AND item IS NOT NULL
    GROUP BY name ORDER BY count DESC, name LIMIT 20"""
ITEMS = f"""
    SELECT v.page, v.item, v.count, CASE v.page
        WHEN 'mp' THEN CASE WHEN v.item ~ '^-?[0-9]{{1,18}}$' THEN
            (SELECT first_name || ' ' || last_name FROM mps
                WHERE id = v.item::bigint) END
        WHEN 'vote' THEN CASE WHEN v.item ~ '^-?[0-9]{{1,18}}$' THEN
            (SELECT left(coalesce(question, formulation), 160) FROM votes
                WHERE id = v.item::bigint) END
        WHEN 'interview' THEN (SELECT left(title, 160) FROM documents
            WHERE doc_type = 'youtube_interview'
            AND metadata->>'video_id' = v.item LIMIT 1) END AS name
    FROM (SELECT page, item, count(*) FROM page_views
        WHERE viewed_at > {SINCE} AND page <> 'out' AND item IS NOT NULL
        GROUP BY page, item ORDER BY count DESC, page, item LIMIT 20) v
    ORDER BY v.count DESC, v.page, v.item"""
KINDS = f"""
    SELECT name, count(*) FROM query_log q CROSS JOIN LATERAL (
        SELECT DISTINCT unnest(CASE WHEN cardinality(tools_called) > 0
            THEN tools_called ELSE '{{none}}' END) AS name) t
    WHERE asked_at > {SINCE} GROUP BY name ORDER BY count DESC, name"""
QUESTIONS = f"""
    SELECT asked_at, status, error, question,
        coalesce(ARRAY(SELECT DISTINCT unnest(tools_called) ORDER BY 1), '{{}}')
            AS tools, cost_usd::float, latency_ms / 1000.0 AS seconds
    FROM query_log WHERE asked_at > {SINCE} ORDER BY asked_at DESC LIMIT 100"""


ENDINGS = f"""
    SELECT status AS name, count(*) FROM query_log
    WHERE asked_at > {SINCE} AND status IS NOT NULL
    GROUP BY status ORDER BY count DESC, name"""
TURN_MS = f"""
    SELECT percentile_cont(ARRAY[0.5, 0.95]) WITHIN GROUP (ORDER BY latency_ms) AS ms
    FROM query_log WHERE asked_at > {SINCE} AND steps::text LIKE '%%"model:%%'"""
TIMINGS = f"""
    SELECT s->>'step' AS step, count(*),
        round(percentile_cont(0.5) WITHIN GROUP (ORDER BY (s->>'ms')::float))::int
            AS median_ms,
        round(percentile_cont(0.95) WITHIN GROUP (ORDER BY (s->>'ms')::float))::int
            AS p95_ms,
        count(*) FILTER (WHERE s ? 'error') AS failed,
        coalesce(sum((s->>'cost_usd')::float), 0) AS cost_usd
    FROM query_log, jsonb_array_elements(steps) s
    WHERE asked_at > {SINCE} GROUP BY 1 ORDER BY sum((s->>'ms')::float) DESC, 1"""


def collect(conn, days: int) -> Stats:
    params = {
        "days": days,
        "free": accounts.FREE_QUESTIONS,
        "fallback": CHAT_FALLBACK_MODEL,
    }
    cursor = conn.cursor(row_factory=dict_row)

    def rows(sql: str) -> list[dict]:
        return cursor.execute(sql, params).fetchall()

    today = conn.execute(f"SELECT {counters.TODAY}").fetchone()[0]
    series = counters.series(conn, today - timedelta(days=2 * days - 1))
    earlier, period = series[:days], series[days:]

    def total(part: list[dict], *names: str) -> dict:
        return {name: sum(day[name] or 0 for day in part) for name in names}

    joined = {row["day"]: row["count"] for row in rows(NEW_ACCOUNTS)}
    compared = tuple(Before.model_fields)
    return Stats(
        totals={
            **rows(TOTALS)[0],
            **total(period, *compared, "phone_views", "useful", "not_useful"),
        },
        before=total(earlier, *compared),
        days=[
            {
                **total([day], "views", "questions", "failed", "cost_usd"),
                "day": day["day"],
                "median_ms": day["median_ms"] and round(day["median_ms"]),
                "accounts": joined.get(day["day"], 0),
            }
            for day in period
        ],
        hours=rows(HOURS),
        budget=Budget(
            spent_usd=limits.spent_today(conn), limit_usd=max(0, limits.DAILY_COST_USD)
        ),
        lengths=rows(LENGTHS),
        searches=rows(SEARCHES)[0],
        documents=rows(DOCUMENTS),
        models=rows(MODELS),
        counted=rows(COUNTED),
        campaigns=rows(CAMPAIGNS),
        rated_down=rows(RATED_DOWN),
        freshness=rows(FRESHNESS)[0],
        pages=rows(PAGES),
        steps=rows(STEPS),
        sources=rows(SOURCES),
        links_out=rows(LINKS_OUT),
        items=rows(ITEMS),
        kinds=rows(KINDS),
        endings=rows(ENDINGS),
        turn_ms=[round(ms) for ms in rows(TURN_MS)[0]["ms"] or []],
        timings=rows(TIMINGS),
        questions=rows(QUESTIONS),
    )


def router(connection, address) -> APIRouter:
    Conn = Annotated[psycopg.Connection, Depends(connection)]
    Session = Annotated[
        str | None, Cookie(alias=accounts.SESSION, include_in_schema=False)
    ]
    api = APIRouter(prefix="/api")

    @api.post("/views", status_code=204)
    def add_view(view: View, conn: Conn, request: Request, session: Session = None):
        """Count a page. Robots and the operator are left out, and so is anything
        above an hourly limit, without an error: nobody is waiting for this."""
        if (
            BOTS.search(request.headers.get("user-agent", "bot"))
            or accounts.is_admin(conn, session)
            or views.take(address(request)) is not None
        ):
            return
        conn.execute(
            "INSERT INTO page_views (id, page, item, from_page, source, phone, "
            "campaign) VALUES (%(id)s, %(page)s, %(item)s, %(from_page)s, %(source)s, "
            "%(phone)s, %(campaign)s) ON CONFLICT (id) DO NOTHING",
            view.model_dump(),
        )

    @api.post("/happenings", status_code=204)
    def add_happening(
        what: Happening, conn: Conn, request: Request, session: Session = None
    ):
        """Count something done or gone wrong on a page: one more today. Robots, the
        operator and floods are left out, as for pages."""
        if (
            BOTS.search(request.headers.get("user-agent", "bot"))
            or accounts.is_admin(conn, session)
            or happenings.take(address(request)) is not None
        ):
            return
        counters.add(conn, what.kind, what.name)

    @api.post("/turns/{turn_id}/rating", status_code=204)
    def rate(turn_id: UUID, rating: Rating, conn: Conn, request: Request):
        """Say whether an answer was useful; the last word counts. It is kept with
        the answer, without who gave it."""
        if ratings.take(address(request)) is not None:
            raise HTTPException(429, "too_many_ratings")
        kept = conn.execute(
            "INSERT INTO answer_feedback (turn_id, useful, reason) "
            "SELECT id, %s, %s FROM conversation_turns WHERE id = %s "
            "ON CONFLICT (turn_id) DO UPDATE SET useful = excluded.useful, "
            "reason = excluded.reason, rated_at = now()",
            (rating.useful, None if rating.useful else rating.reason, turn_id),
        ).rowcount
        if not kept:
            raise HTTPException(404, "No such answer.")

    @api.post("/views/{view_id}/seconds", status_code=204)
    def add_seconds(view_id: UUID, time: Seconds, conn: Conn, request: Request):
        """How long a page has been visible so far: never less than it said
        before, never more than has passed, and at most an hour."""
        if (
            BOTS.search(request.headers.get("user-agent", "bot"))
            or seconds_by_address.take(address(request)) is not None
        ):
            return
        conn.execute(
            "UPDATE page_views SET seconds = greatest(seconds, least(%s, 3600, "
            "ceil(extract(epoch FROM now() - viewed_at))::int)) "
            "WHERE id = %s AND viewed_at > now() - interval '1 day'",
            (min(time.seconds, 3600), view_id),
        )

    @api.get("/admin/stats")
    def stats(
        conn: Conn,
        days: Annotated[int, Query(ge=1, le=365)] = 30,
        session: Session = None,
    ) -> Stats:
        if not accounts.is_admin(conn, session):
            raise HTTPException(403, "admin_only")
        return collect(conn, days)

    return api
