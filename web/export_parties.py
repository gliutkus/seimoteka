"""Refresh the read-only UI snapshot: PYTHONPATH=. python web/export_parties.py"""

import json
from collections import Counter
from pathlib import Path

import psycopg

from ingest.config import DATABASE_URL
from ingest.http import fetch_bytes
from ingest.programmes import PDF_URL, read_programmes

OUT = Path(__file__).parent / "public" / "parties"
CHOICES = ["uz", "pries", "susilaike", "a", "b", "nebalsavo"]


def save(name, value):
    (OUT / f"{name}.json").write_text(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n"
    )


def main():
    programmes = read_programmes()
    OUT.mkdir(exist_ok=True)
    (OUT / "vrk-2024.pdf").write_bytes(
        fetch_bytes(PDF_URL, suffix=".pdf", offline=True)
    )
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL TIME ZONE 'Europe/Vilnius'")
        votes = conn.execute("""
            SELECT v.id, voted_at::date::text,
                   coalesce(v.question,al.title,v.formulation),
                   v.formulation, v.result, ai.document_url,
                   coalesce(v.bill_number,ai.bill_number)
            FROM votes v LEFT JOIN agenda_lines al ON al.id=v.agenda_line_id
            LEFT JOIN agenda_items ai ON ai.id=v.agenda_item_id
            WHERE v.has_individual_results AND v.term_id=10
            ORDER BY voted_at DESC,v.id
        """).fetchall()
        save("votes", votes)
        directory = []
        for p in programmes:
            people = conn.execute(
                """
                SELECT id,full_name,date_from::text,date_to::text FROM mps
                WHERE term_id=10 AND nominated_by=%s ORDER BY last_name,first_name
            """,
                (p.party,),
            ).fetchall()
            totals = {}
            activity = {m[0]: [0, 0] for m in people}
            for vid, mid, choice in conn.execute(
                """
                SELECT vote_id,mp_id,choice FROM mp_votes
                WHERE mp_id=ANY(%s)""",
                (list(activity),),
            ):
                totals.setdefault(vid, Counter())[choice] += 1
                activity[mid][0] += int(choice != "nebalsavo")
                activity[mid][1] += 1
            serving = conn.execute(
                """
                SELECT count(*) FROM mps WHERE term_id=10 AND nominated_by=%s
                AND date_from <= current_date
                AND (date_to IS NULL OR date_to >= current_date)
            """,
                (p.party,),
            ).fetchone()[0]
            directory.append(
                dict(id=p.number, name=p.party, size=len(people), serving=serving)
            )
            save(
                p.number,
                dict(
                    page=p.page,
                    slogan=p.slogan,
                    passages=[dict(heading=h, text=s) for h, s, _ in p.units],
                    members=[
                        dict(
                            id=i,
                            name=n,
                            start=a,
                            end=b,
                            voted=activity[i][0],
                            listed=activity[i][1],
                        )
                        for i, n, a, b in people
                    ],
                    counts={i: [totals[i][c] for c in CHOICES] for i in sorted(totals)},
                ),
            )
        save("index", directory)


if __name__ == "__main__":
    main()
