"""Statistics for the operator: which pages people open, where they come from and
go, how long they stay, and what they ask.

Counted without following anyone. The page says only what kind of page it is,
which page of this site or which other site it was opened from, and how long it was
visible; nothing ties two views together, so there are no visitor counts and no
paths longer than one step. No cookie is used and no IP address stored. Browsers
that ask not to be tracked send nothing (web/src/track.ts).

Only an address in ADMIN_EMAILS sees the result (api/accounts.py).
"""

import re
from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, field_validator

from . import accounts, limits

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


class View(BaseModel):
    id: UUID
    page: Page | Literal["out"]
    item: str | None = Field(None, pattern=r"^[\w.-]{1,100}$")
    from_page: Page | None = None
    source: str | None = Field(None, pattern=HOST)
    phone: bool = False

    @field_validator("item")
    @classmethod
    def an_id_the_record_could_have(cls, item: str | None) -> str | None:
        """A longer number than a bigint holds is no vote's and no MP's."""
        if item and re.fullmatch(r"-?[0-9]{19,}", item):
            raise ValueError("not an id")
        return item


class Seconds(BaseModel):
    seconds: int = Field(ge=0)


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


class Day(BaseModel):
    day: date
    views: int
    questions: int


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
    days: list[Day]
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
    WITH v AS (SELECT * FROM page_views WHERE viewed_at > {SINCE} AND page <> 'out'),
    q AS (SELECT * FROM conversation_turns WHERE asked_at > {SINCE})
    SELECT (SELECT count(*) FROM v) AS views,
        (SELECT count(*) FROM v WHERE from_page IS NULL) AS arrivals,
        (SELECT count(*) FROM v WHERE phone) AS phone_views,
        (SELECT count(*) FROM q) AS questions,
        (SELECT coalesce(sum(CASE WHEN (usage->>'cost_usd') ~
            '^[0-9]+(\\.[0-9]+)?([eE][+-]?[0-9]+)?$'
            THEN (usage->>'cost_usd')::numeric ELSE 0 END), 0) FROM q) AS cost_usd,
        (SELECT count(*) FROM q WHERE error IS NOT NULL) AS failed,
        (SELECT count(*) FROM users) AS accounts,
        (SELECT count(*) FROM users WHERE created_at > {SINCE}) AS new_accounts,
        (SELECT count(*) FROM visitors WHERE last_at > {SINCE}) AS free_browsers,
        (SELECT count(*) FROM visitors WHERE last_at > {SINCE}
            AND questions >= %(free)s AND %(free)s > 0) AS free_used_up"""
DAYS = """
    WITH span AS (
        SELECT (now() AT TIME ZONE 'Europe/Vilnius')::date
                   - (%(days)s::int - 1) AS first_day,
               (now() AT TIME ZONE 'Europe/Vilnius')::date AS last_day
    ), bounds AS (
        SELECT first_day, last_day,
               (first_day::timestamp AT TIME ZONE 'Europe/Vilnius') AS since_ts
        FROM span
    ), v AS (
        SELECT (viewed_at AT TIME ZONE 'Europe/Vilnius')::date AS day, count(*) AS views
        FROM page_views, bounds
        WHERE viewed_at >= bounds.since_ts AND page <> 'out'
        GROUP BY 1
    ), q AS (
        SELECT (asked_at AT TIME ZONE 'Europe/Vilnius')::date AS day,
               count(*) AS questions
        FROM conversation_turns, bounds
        WHERE asked_at >= bounds.since_ts
        GROUP BY 1
    )
    SELECT d::date AS day,
           coalesce(v.views, 0) AS views,
           coalesce(q.questions, 0) AS questions
    FROM bounds, generate_series(bounds.first_day, bounds.last_day, interval '1 day') d
    LEFT JOIN v ON v.day = d::date
    LEFT JOIN q ON q.day = d::date
    ORDER BY d"""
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
    params = {"days": days, "free": accounts.FREE_QUESTIONS}
    cursor = conn.cursor(row_factory=dict_row)

    def rows(sql: str) -> list[dict]:
        return cursor.execute(sql, params).fetchall()

    return Stats(
        totals=rows(TOTALS)[0],
        days=rows(DAYS),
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
            "INSERT INTO page_views (id, page, item, from_page, source, phone) "
            "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
            (view.id, view.page, view.item, view.from_page, view.source, view.phone),
        )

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
