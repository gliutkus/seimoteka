"""Fill gaps in published vote pages. Preview by default, --apply spends credits.

python -m rag.explain_batch --days 5
python -m rag.explain_batch --days 5 --apply --limit 50

The server's daily job (ingest.daily) runs `daily`: a limit in dollars a day, and
votes wait for their sitting's transcript, so that an explanation is not written
without what was said.
"""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg

from ingest.config import DATA_DIR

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
# Only votes whose sitting's transcript is loaded, or which waited long enough.
READY = PENDING.replace(
    "ORDER BY",
    """AND (v.voted_at < now() - interval '3 days' OR EXISTS (
      SELECT FROM sittings s JOIN documents d ON d.source_url = s.stenogram_url
      WHERE s.id = v.sitting_id))
ORDER BY""",
)
LEDGER = DATA_DIR / "seimas_explanations.json"  # today's cost, and failures by vote
WORST = 0.07  # dollars: the dearest of the first 131 explanations
TRIES = 3  # a vote that failed this often is left alone
# A reviewer or a single-vote run may have saved a result during generation.
INSERT = """
INSERT INTO vote_explanations (vote_id, content, model, checker)
VALUES (%s, %s, %s, %s) ON CONFLICT (vote_id) DO NOTHING
"""


def save(conn, vote_id: int, result: dict) -> int:
    result.update(model=explain.CHAT_MODEL, checker=explain.CHECK_MODEL)
    return conn.execute(
        INSERT, (vote_id, explain.Jsonb(result), result["model"], result["checker"])
    ).rowcount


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
            status = "saved" if save(conn, vote_id, result) else "already saved"
        except Exception as exc:
            failed += 1
            status = f"failed: {type(exc).__name__}: {exc}"
        print(
            json.dumps({"vote_id": vote_id, "status": status, "reported_usd": spent}),
            flush=True,
        )
    return failed


def daily(conn, *, budget: float, days: int = 14, ledger: Path = LEDGER) -> dict:
    """Explain the newest votes that have no explanation, until the day's cost could
    pass `budget` dollars. A failure without a known cost counts as WORST."""
    today = datetime.now(VILNIUS).date()
    try:
        book = json.loads(ledger.read_text("utf-8"))
    except FileNotFoundError:
        book = {}
    spent = book.get("spent", 0.0) if book.get("day") == str(today) else 0.0
    failed = book.get("failed", {})

    def write() -> None:
        part = ledger.with_name(f"{ledger.name}.part")
        part.write_text(
            json.dumps({"day": str(today), "spent": spent, "failed": failed}), "utf-8"
        )
        part.replace(ledger)

    first = today - timedelta(days=days - 1)
    ids = [
        vote_id
        for (vote_id,) in conn.execute(READY, (first, today + timedelta(days=1), None))
        if failed.get(str(vote_id), 0) < TRIES
    ]
    done = wrong = 0
    for vote_id in ids:
        if spent + WORST > budget:
            break
        cost = WORST
        try:
            result = explain.explain(conn, vote_id)
            cost = result["usage"]["cost_usd"]
            if not result["summary"]:
                raise ValueError("no summary passed verification")
            save(conn, vote_id, result)
            done += 1
            failed.pop(str(vote_id), None)
        except Exception as exc:
            wrong += 1
            failed[str(vote_id)] = failed.get(str(vote_id), 0) + 1
            print(f"vote {vote_id}: {type(exc).__name__}: {exc}", flush=True)
        spent += cost
        write()
    return {
        "explained": done,
        "failed": wrong,
        "waiting": len(ids) - done - wrong,
        "spent_today_usd": round(spent, 4),
    }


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
