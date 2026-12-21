"""Refresh the read-only UI snapshot: PYTHONPATH=. python web/export_parties.py

On the server the files go to SITE_DATA. The programmes do not change, so there they
are taken from the files built into the image, not read from the booklet again."""

import json
import os
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import psycopg

from ingest.config import DATABASE_URL
from ingest.http import fetch_bytes
from ingest.programmes import PDF_URL, read_programmes

WEB = Path(__file__).parent
SITE_DATA = os.getenv("SITE_DATA")
OUT = Path(SITE_DATA or WEB / "public") / "parties"
CHOICES = ["uz", "pries", "susilaike", "a", "b", "nebalsavo"]


def save(name, value):
    target = OUT / f"{name}.json"
    part = target.with_name(f"{target.name}.part")
    part.write_text(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    part.replace(target)
    return target.name


def built_programmes(folder):
    """The programmes as the last export from the booklet wrote them."""

    def read(name):
        return json.loads((folder / f"{name}.json").read_text("utf-8"))

    for party in read("index"):
        page = read(party["id"])
        yield SimpleNamespace(
            number=party["id"],
            party=party["name"],
            page=page["page"],
            slogan=page["slogan"],
            units=[(p["heading"], p["text"], None) for p in page["passages"]],
        )


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if SITE_DATA:
        programmes = list(built_programmes(WEB / "dist" / "parties"))
    else:
        programmes = read_programmes()
        pdf_part = OUT / "vrk-2024.pdf.part"
        pdf_part.write_bytes(fetch_bytes(PDF_URL, suffix=".pdf", offline=True))
        pdf_part.replace(OUT / "vrk-2024.pdf")
    written = set()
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
        written.add(save("votes", votes))
        # Bulk-fetch all term-10 MPs and their votes once instead of per party.
        by_party: dict[str, list[tuple]] = {}
        serving_by_party: Counter[str] = Counter()
        mp_party: dict[int, str] = {}
        for mp_id, full_name, start, end, nominated_by, is_serving in conn.execute("""
            SELECT id, full_name, date_from::text, date_to::text, nominated_by,
                   (date_from <= current_date
                    AND (date_to IS NULL OR date_to >= current_date))
            FROM mps WHERE term_id=10 AND nominated_by IS NOT NULL
            ORDER BY last_name, first_name
        """):
            by_party.setdefault(nominated_by, []).append((mp_id, full_name, start, end))
            mp_party[mp_id] = nominated_by
            if is_serving:
                serving_by_party[nominated_by] += 1
        totals_by_party: dict[str, dict[int, Counter]] = {}
        activity: dict[int, list[int]] = {mid: [0, 0] for mid in mp_party}
        for vid, mid, choice in conn.execute(
            "SELECT vote_id, mp_id, choice FROM mp_votes WHERE mp_id = ANY(%s)",
            (list(mp_party),),
        ):
            party_name = mp_party[mid]
            totals_by_party.setdefault(party_name, {}).setdefault(vid, Counter())[
                choice
            ] += 1
            activity[mid][0] += int(choice != "nebalsavo")
            activity[mid][1] += 1
        directory = []
        for p in programmes:
            people = by_party.get(p.party, [])
            totals = totals_by_party.get(p.party, {})
            directory.append(
                dict(
                    id=p.number,
                    name=p.party,
                    size=len(people),
                    serving=serving_by_party.get(p.party, 0),
                )
            )
            written.add(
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
                        counts={
                            i: [totals[i][c] for c in CHOICES] for i in sorted(totals)
                        },
                    ),
                )
            )
        written.add(save("index", directory))
    for stale in OUT.glob("*.json"):
        if stale.name not in written:
            stale.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
