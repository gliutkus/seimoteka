"""Fill gaps in published vote pages. Preview by default, --apply spends credits.

python -m rag.explain_batch --days 5
python -m rag.explain_batch --days 5 --apply --limit 50
"""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import psycopg

from . import explain

VILNIUS = ZoneInfo("Europe/Vilnius")
PENDING = """
SELECT id FROM votes v
WHERE has_individual_results
  AND voted_at >= (%s::date::timestamp AT TIME ZONE 'Europe/Vilnius')
  AND voted_at < (%s::date::timestamp AT TIME ZONE 'Europe/Vilnius')
  AND NOT EXISTS (SELECT FROM vote_explanations e WHERE e.vote_id = v.id)
ORDER BY voted_at DESC, id
LIMIT %s
"""
# A reviewer or a single-vote run may have saved a result during generation.
INSERT = """
INSERT INTO vote_explanations (vote_id, content, model, checker)
VALUES (%s, %s, %s, %s) ON CONFLICT (vote_id) DO NOTHING
"""


def run(conn, *, through: date, days: int, limit: int | None, apply: bool):
    if days < 1 or (limit is not None and limit < 1):
        raise ValueError("days and limit must be positive")
    first = through - timedelta(days=days - 1)
    ids = [
        row[0]
        for row in conn.execute(PENDING, (first, through + timedelta(days=1), limit))
    ]
    print(f"{first} to {through}: {len(ids)} missing votes selected", flush=True)
    if not apply:
        print(ids)
        return 0
    failed = 0
    spent = 0.0
    for vote_id in ids:
        try:
            result = explain.explain(conn, vote_id)
            spent += result["usage"]["cost_usd"]
            if not result["summary"]:
                raise ValueError("no summary passed verification")
            result.update(model=explain.CHAT_MODEL, checker=explain.CHECK_MODEL)
            inserted = conn.execute(
                INSERT,
                (vote_id, explain.Jsonb(result), result["model"], result["checker"]),
            ).rowcount
            status = "saved" if inserted else "already saved"
        except Exception as exc:
            failed += 1
            status = f"failed: {type(exc).__name__}: {exc}"
        print(
            json.dumps({"vote_id": vote_id, "status": status, "reported_usd": spent}),
            flush=True,
        )
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--through", type=date.fromisoformat, default=datetime.now(VILNIUS).date()
    )
    parser.add_argument("--days", type=int, default=5)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with psycopg.connect(explain.DATABASE_URL, autocommit=True) as conn:
        if (
            args.apply
            and not conn.execute(
                "SELECT pg_try_advisory_lock(hashtext('seimoteka.explain_batch'))"
            ).fetchone()[0]
        ):
            raise SystemExit("Another explanation batch is running")
        if run(conn, **vars(args)):
            raise SystemExit("Some votes failed. Rerun to retry missing explanations.")


if __name__ == "__main__":
    main()
