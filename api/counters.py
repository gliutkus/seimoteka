"""How many times something happened on a day, without who or when exactly.

`add` counts one thing now. `roll_up` keeps the totals of each finished day, which
retention.py calls before it deletes the rows they were counted from, so the
statistics (stats.py) can compare months. Days are Vilnius days.
"""

import logging

import psycopg
from psycopg.rows import dict_row

log = logging.getLogger(__name__)

TODAY = "(now() AT TIME ZONE 'Europe/Vilnius')::date"
ADD = f"""
    INSERT INTO counters AS c (day, kind, name, n) VALUES ({TODAY}, %s, %s, 1)
    ON CONFLICT (day, kind, name) DO UPDATE SET n = c.n + 1"""


def add(conn, kind: str, name: str) -> None:
    """Count one more. What is being counted goes on when this fails."""
    try:
        conn.execute(ADD, (kind, name))
    except psycopg.Error as exc:
        log.warning("%s %s was not counted: %s", kind, name, exc)


# The totals of a day, each with the rows still there. A cost is only added up when
# it is a number: `usage` is JSON.
DAILY = (
    "views",
    "arrivals",
    "phone_views",
    "questions",
    "failed",
    "cost_usd",
    "median_ms",
    "useful",
    "not_useful",
)
COST = r"""coalesce(sum(CASE WHEN (usage->>'cost_usd') ~
    '^[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?$'
    THEN (usage->>'cost_usd')::numeric ELSE 0 END), 0)"""


def _by_day(columns: str, table: str, at: str, where: str = "true") -> str:
    return f"""(SELECT ({at} AT TIME ZONE 'Europe/Vilnius')::date AS day, {columns}
        FROM {table} WHERE {where}
        AND {at} >= %(first)s::date::timestamp AT TIME ZONE 'Europe/Vilnius'
        GROUP BY 1)"""


# A turn that called no model (refused by a screen) says nothing about speed.
LIVE = f"""
    SELECT day, {", ".join(DAILY)} FROM {
    _by_day(
        "count(*) AS views, count(*) FILTER (WHERE from_page IS NULL) AS arrivals, "
        "count(*) FILTER (WHERE phone) AS phone_views",
        "page_views",
        "viewed_at",
        "page <> 'out'",
    )
} v FULL JOIN {
    _by_day(
        "count(*) AS questions, count(*) FILTER (WHERE error IS NOT NULL) AS failed, "
        f"{COST} AS cost_usd",
        "conversation_turns",
        "asked_at",
    )
} q USING (day) FULL JOIN {
    _by_day(
        "percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms)::numeric AS median_ms",
        "query_log",
        "asked_at",
        """steps::text LIKE '%%"model:%%'""",
    )
} l USING (day) FULL JOIN {
    _by_day(
        "count(*) FILTER (WHERE useful) AS useful, "
        "count(*) FILTER (WHERE NOT useful) AS not_useful",
        "answer_feedback",
        "rated_at",
    )
} f USING (day)"""
# Once kept, a day's totals do not change: its rows may be partly deleted by then.
ROLL_UP = f"""
    INSERT INTO counters (day, kind, name, n)
    SELECT day, 'daily', t.name, t.n FROM ({LIVE}) live
    CROSS JOIN LATERAL (VALUES {
    ", ".join(f"('{name}', {name}::numeric)" for name in DAILY)
}) AS t (name, n)
    WHERE day < {TODAY} AND t.n > 0
    ON CONFLICT DO NOTHING"""


def roll_up(conn) -> None:
    conn.execute(ROLL_UP, {"first": "2026-01-01"})


# Every day from `first` to today: what was kept of it, or else what its rows say.
SERIES = f"""
    WITH live AS ({LIVE}), kept AS (
        SELECT day, {
    ", ".join(f"max(n) FILTER (WHERE name = '{name}') AS {name}" for name in DAILY)
}
        FROM counters WHERE kind = 'daily' AND day >= %(first)s::date GROUP BY day
    )
    SELECT d::date AS day, {
    ", ".join(f"coalesce(kept.{name}, live.{name}) AS {name}" for name in DAILY)
}
    FROM generate_series(%(first)s::date, {TODAY}, interval '1 day') d
    LEFT JOIN live ON live.day = d::date LEFT JOIN kept ON kept.day = d::date
    ORDER BY d"""


def series(conn, first) -> list[dict]:
    cursor = conn.cursor(row_factory=dict_row)
    return cursor.execute(SERIES, {"first": first}).fetchall()
