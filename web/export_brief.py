"""Refresh the homepage snapshot with PYTHONPATH=. python web/export_brief.py."""

import json
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from ingest.config import DATABASE_URL

OUT = Path(__file__).parent / "public" / "brief"


def write(key, data):
    target = OUT / f"{key}.json"
    part = target.with_name(f"{target.name}.part")
    part.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    part.replace(target)
    return target.name


def main():
    days = {}
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL TIME ZONE 'Europe/Vilnius'")
        for key, sql in [
            (
                "votes",
                """
                SELECT voted_at::date::text AS day, to_char(voted_at,'HH24:MI') AS time,
                       v.id, coalesce(v.question, al.title, v.formulation) AS title,
                       v.result, v.formulation AS motion
                FROM votes v LEFT JOIN agenda_lines al ON al.id=v.agenda_line_id
                WHERE v.term_id=10 AND v.has_individual_results
                ORDER BY v.voted_at DESC, v.id
            """,
            ),
            (
                "agenda",
                """
                SELECT starts_at::date::text AS day,
                       to_char(a.planned_from,'HH24:MI') AS time, a.title, a.stage,
                       coalesce(nullif(a.document_url,''),s.page_url) AS url
                FROM sittings s JOIN agenda_items a ON a.sitting_id=s.id
                WHERE s.term_id=10 AND s.starts_at IS NOT NULL
                ORDER BY s.starts_at, a.planned_from, a.id DESC
            """,
            ),
        ]:
            for row in conn.execute(sql):
                day = row.pop("day")
                days.setdefault(day, {"agenda": [], "votes": []})[key].append(row)
    OUT.mkdir(parents=True, exist_ok=True)
    written = set()
    for month in sorted({d[:7] for d in days}):
        written.add(
            write(month, {d: items for d, items in days.items() if d.startswith(month)})
        )
    written.add(
        write(
            "index",
            {
                d: [len(items["votes"]), len(items["agenda"])]
                for d, items in sorted(days.items())
            },
        )
    )
    for stale in OUT.glob("*.json"):
        if stale.name not in written:
            stale.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
