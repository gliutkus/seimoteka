"""Agendas of the sittings held and planned, from the open data API of the Seimas.

    uv run python -m ingest.agenda

Reads only the XML services at apps.lrs.lt/sip: the sessions, the sittings of the
current one, and the agenda of each sitting that may still change. That API answers
the server and refuses some other addresses; a refusal raises Blocked and is not
retried. Votes come from data.gov.lt (ingest.portal), which has no agendas.

A sitting not held yet has no start time in the list of sittings, only in its own
agenda, which may still be empty: that is a planned sitting without an agenda.
"""

from __future__ import annotations

import fcntl
import json
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timedelta

import psycopg

from . import config, seimas

LOCK = config.DATA_DIR / "seimas_harvest.lock"  # one network job against the Seimas
# The agenda of a sitting held this long ago no longer changes.
SETTLED = timedelta(days=3)
CHECKED = "agenda_checked_at"  # in dataset_meta: when the listings were last read

AGENDA_SQL = f"""{seimas.AGENDA_SQL}
    ON CONFLICT (id) DO UPDATE SET sitting_id = EXCLUDED.sitting_id,
        number = EXCLUDED.number, title = EXCLUDED.title, stage = EXCLUDED.stage,
        bill_number = EXCLUDED.bill_number, document_url = EXCLUDED.document_url,
        planned_from = EXCLUDED.planned_from, planned_to = EXCLUDED.planned_to,
        rapporteurs = EXCLUDED.rapporteurs
"""
# Taken off the agenda. An item somebody voted on stays.
WITHDRAWN_SQL = """
    DELETE FROM agenda_items a
    WHERE sitting_id = ANY(%s) AND id <> ALL(%s)
      AND NOT EXISTS (SELECT FROM votes v WHERE v.agenda_item_id = a.id)
"""
# Planned, then cancelled.
CANCELLED_ITEMS_SQL = """
    DELETE FROM agenda_items WHERE sitting_id IN
        (SELECT id FROM sittings WHERE starts_at > now() AND id <> ALL(%s))
"""
CANCELLED_SQL = "DELETE FROM sittings WHERE starts_at > now() AND id <> ALL(%s)"


def read(h: seimas.Harvest) -> tuple[seimas.Record, set[int]]:
    """The sessions, sittings and agenda items, and the id of every sitting listed."""
    rec, listed = seimas.Record(), set()
    for s in h.need(seimas.sessions_url(), force=True).iter("SeimoSesija"):
        session_id = int(s.get("sesijos_id"))
        ended = seimas.day(s.get("data_iki"))
        rec.sessions.append(
            {
                "id": session_id,
                "term_id": config.TERM_ID,
                "number": int(s.get("numeris")),
                "label": seimas.clean(s.get("pavadinimas")),
                "date_from": seimas.day(s.get("data_nuo")),
                "date_to": ended,
            }
        )
        listing = h.need(seimas.sittings_url(session_id), force=h.recent(ended))
        for p in listing.iter("SeimoPosėdis"):
            sitting_id = int(p.get("posėdžio_id"))
            listed.add(sitting_id)
            held = seimas.day(p.get("pradžia"))
            changing = held is None or h.today - held <= SETTLED
            body = h.get(seimas.agenda_url(sitting_id), force=changing)
            if body is None:
                continue  # what is already loaded stays
            seimas.read_sitting(p, session_id, rec)
            sitting = rec.sittings[-1]
            if sitting["starts_at"] is None:
                planned = ET.fromstring(body).find("SeimoPosėdis")
                if planned is not None:
                    sitting["starts_at"] = seimas.local_time(planned.get("laikas_nuo"))
    return rec, listed


def store(conn, rec: seimas.Record, listed: set[int]) -> Counter:
    items = {a["id"]: a for a in reversed(rec.agenda)}
    sittings = [s for s in rec.sittings if s["starts_at"]]
    ids = {s["id"] for s in sittings}
    items = {i: a for i, a in items.items() if a["sitting_id"] in ids}
    checked = datetime.now(seimas.VILNIUS).isoformat(timespec="seconds")
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(seimas.SESSIONS_SQL, rec.sessions)
        cur.executemany(seimas.SITTINGS_SQL, sittings)
        cur.executemany(AGENDA_SQL, list(items.values()))
        # An empty agenda does not withdraw what an earlier answer listed.
        filled = {a["sitting_id"] for a in items.values()}
        withdrawn = cur.execute(WITHDRAWN_SQL, (list(filled), list(items))).rowcount
        cur.execute(CANCELLED_ITEMS_SQL, (list(listed),))
        cur.execute(CANCELLED_SQL, (list(listed),))
        cur.execute(seimas.META_SQL, (CHECKED, checked))
    return Counter(sittings=len(sittings), items=len(items), withdrawn=withdrawn)


def refresh(conn) -> dict:
    """Read the agendas and load them. `conn` is in autocommit mode."""
    with LOCK.open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SystemExit("another Seimas harvest is running") from exc
        h = seimas.Harvest()
        rec, listed = read(h)
    if not listed:
        raise ValueError("the Seimas lists no sittings; nothing was changed")
    counts = store(conn, rec, listed)
    return {**counts, "requests": h.requests, "failed": h.failed[:10]}


if __name__ == "__main__":
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as connection:
        print(json.dumps(refresh(connection), ensure_ascii=False, indent=2))
