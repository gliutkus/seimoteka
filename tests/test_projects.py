"""Projects by who submitted them, on a schema of its own made from db/schema.sql."""

from uuid import uuid4

import psycopg
import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api import projects  # noqa: E402
from ingest.config import DATABASE_URL  # noqa: E402
from ingest.db import SCHEMA  # noqa: E402

PARTY, OTHER = "Pirmasis sąrašas", "Antrasis sąrašas"


@pytest.fixture
def store():
    try:
        conn = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=2)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable")
    schema = f"test_{uuid4().hex[:8]}"
    try:
        conn.execute(f"CREATE SCHEMA {schema}")
        conn.execute(f"SET search_path TO {schema}, public")
        conn.execute(SCHEMA.read_text("utf-8"))
        conn.execute(
            "INSERT INTO terms (id, label) VALUES (10, 't');"
            "INSERT INTO sessions (id, term_id, label) VALUES (1, 10, 's')"
        )
        for mp, name, party in ((1, "Pirma", PARTY), (2, "Antra", PARTY)) + (
            (3, "Trečia", OTHER),
        ):
            conn.execute(
                "INSERT INTO mps (id, term_id, first_name, last_name, nominated_by, "
                "date_from) VALUES (%s, 10, 'Vardė', %s, %s, '2024-11-14')",
                (mp, name, party),
            )
        yield conn
    finally:
        conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        conn.close()


@pytest.fixture
def client(store):
    app = FastAPI()

    def connection():
        yield store

    app.include_router(projects.router(connection))
    return TestClient(app)


def text(store, number, day, signers=(), statement="named", role=None, title=None):
    """A bill text and its signers: (mp id, capacity) or (mp id, capacity, True)."""
    title = f"{title or 'Miškų įstatymo 5 straipsnio pakeitimo įstatymo projektas'}"
    document = store.execute(
        "INSERT INTO documents (doc_type, title, doc_date, term_id, source_url, "
        "metadata) VALUES ('bill', %s, %s, 10, %s, "
        "jsonb_build_object('bill_number', %s::text)) RETURNING id",
        (
            f"{title} (Nr. {number})",
            day,
            f"https://e-seimas.lrs.lt/{number}",
            number.removesuffix("GR"),
        ),
    ).fetchone()[0]
    store.execute(
        "INSERT INTO bill_submissions VALUES (%s, %s, %s)", (document, statement, role)
    )
    for n, (mp, capacity, *withdrawn) in enumerate(signers):
        store.execute(
            "INSERT INTO bill_submitters (document_id, ordinal, printed, capacity, "
            "mp_id, withdrawn) VALUES (%s, %s, 'Vardas', %s, %s, %s)",
            (document, n, capacity, mp, bool(withdrawn)),
        )


def stage(store, number, day, name):
    sitting = store.execute(
        "INSERT INTO sittings (id, session_id, term_id, starts_at, page_url) "
        "SELECT coalesce(max(id), 0) + 1, 1, 10, %s, 'x' FROM sittings RETURNING id",
        (f"{day} 10:00+02",),
    ).fetchone()[0]
    store.execute(
        "INSERT INTO agenda_items (id, sitting_id, title, stage, bill_number) "
        "VALUES (%s, %s, %s, %s, %s)",
        (sitting, sitting, f"Projektas (Nr. {number})", name, number),
    )


def vote(store, number, at, motion, result, a=None, b=None):
    store.execute(
        "INSERT INTO votes (id, term_id, voted_at, question, formulation, "
        "formulation_a, formulation_b, bill_number, result, total_for, total_against, "
        "total_abstain, total_voted, total_members, source_url, page_url) "
        "SELECT coalesce(min(id), 0) - 1, 10, %s, %s, %s, %s, %s, %s, %s, 1, 0, 0, 1, "
        "141, 'x', 'x' FROM votes",
        (f"{at}+02", f"Projektas (Nr. {number})", motion, a, b, number, result),
    )


def listed(client, **params):
    response = client.get("/api/projects", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_project_is_counted_once_across_its_texts(store, client):
    text(store, "XVP-238", "2025-03-01", [(1, "member"), (3, "member")])
    text(store, "XVP-238(2)", "2025-05-01", [(2, "body")])
    text(store, "XVP-238GR", "2025-07-01", statement="none")
    found = listed(client, party=PARTY)
    assert found["total"] == 1
    item = found["items"][0]
    assert item["project"] == "XVP-238"
    assert item["first_considered"] == "2025-03-01"
    assert [t["number"] for t in item["texts"]] == ["XVP-238", "XVP-238(2)"] + [
        "XVP-238GR"
    ]
    # Signers stay with their own text, whichever list the request was for.
    assert [len(t["signers"]) for t in item["texts"]] == [2, 1, 0]


def test_individual_office_and_body_signatures_are_kept_apart(store, client):
    text(store, "XVP-1", "2025-03-01", [(1, "member")])
    text(store, "XVP-2", "2025-03-02", [(1, "office")])
    text(store, "XVP-3(2)", "2025-03-03", [(1, "body")])
    for capacity, project in (
        ("member", "XVP-1"),
        ("office", "XVP-2"),
        ("body", "XVP-3"),
    ):
        items = listed(client, party=PARTY, capacity=capacity)["items"]
        assert [i["project"] for i in items] == [project]
    assert listed(client, party=OTHER)["total"] == 0


def test_member_counts(store, client):
    text(store, "XVP-1", "2025-03-01", [(1, "member")])
    text(store, "XVP-2", "2025-03-01", [(1, "member"), (3, "member")])
    text(store, "XVP-2(2)", "2025-04-01", [(1, "member"), (2, "member")])
    text(store, "XVP-4", "2025-03-01", [(1, "member", True), (2, "member")])
    text(store, "XIVP-9", "2025-03-01", [(1, "member")])
    text(store, "XVP-5(2)", "2025-03-01", [(1, "body")])
    response = client.get("/api/projects/members", params={"party": PARTY})
    rows = {m["mp_id"]: m for m in response.json()["members"]}
    assert set(rows) == {1, 2}
    counts = ("sole", "joint", "revision_only", "earlier_term", "office", "body")
    assert [rows[1][c] for c in counts] == [1, 1, 0, 1, 0, 1]
    # A withdrawn signature counts for nobody, so the other signer is alone.
    assert [rows[2][c] for c in counts] == [1, 1, 1, 0, 0, 0]


def outcome(client):
    item = listed(client, party=PARTY)["items"][0]
    stage_, decision = item["progress"], item["decision"]
    return stage_ and stage_["stage"], decision and decision["outcome"]


def test_progress_and_outcome_come_only_from_stages_and_votes(store, client):
    text(store, "XVP-1", "2025-03-01", [(1, "member")])
    assert outcome(client) == (None, None)
    stage(store, "XVP-1", "2025-03-01", "Pateikimas")
    assert outcome(client) == ("Pateikimas", None)
    vote(store, "XVP-1", "2025-03-01 11:00", "dėl pritarimo po pateikimo", "nepritarta")
    assert outcome(client) == ("Pateikimas", "not_approved")
    send_back = "už pasiūlymą grąžinti šį projektą iniciatoriams tobulinti"
    won = ("pritarta formuluotei A", send_back, "už pasiūlymą jį atmesti")
    vote(store, "XVP-1", "2025-03-01 11:05", None, *won)
    assert outcome(client) == ("Pateikimas", "returned")
    # Taken up again: the return no longer settles it.
    stage(store, "XVP-1(2)", "2025-05-01", "Svarstymas")
    assert outcome(client) == ("Svarstymas", None)
    # An article's adoption is not the project's.
    vote(store, "XVP-1(2)", "2025-06-01 10:00", "dėl 1 straipsnio", "pritarta")
    assert outcome(client) == ("Svarstymas", None)
    motion = "dėl šio įstatymo priėmimo"
    vote(store, "XVP-1(2)", "2025-06-01 11:00", motion, "sprendimas nepriimtas")
    assert outcome(client) == ("Priėmimas", "no_decision")
    vote(store, "XVP-1(2)", "2025-06-03 11:00", motion, None)
    assert outcome(client) == ("Priėmimas", None)
    vote(store, "XVP-1(2)", "2025-06-05 11:00", motion, "pritarta")
    assert outcome(client) == ("Priėmimas", "adopted")


def test_search_and_filters(store, client):
    text(store, "XVP-1", "2025-03-01", [(1, "member")])
    title = "Seimo nutarimo „Dėl metų paskelbimo“ projektas"
    text(store, "XVP-20", "2025-03-02", [(1, "member")], title=title)
    for params, project in (
        ({"q": "misku"}, "XVP-1"),
        ({"q": "xvp-20"}, "XVP-20"),
        ({"kind": "resolution"}, "XVP-20"),
        ({"kind": "amendment"}, "XVP-1"),
        ({"limit": 1}, "XVP-20"),
        ({"limit": 1, "offset": 1}, "XVP-1"),
    ):
        items = listed(client, party=PARTY, **params)["items"]
        assert [i["project"] for i in items] == [project], params
    assert listed(client, party=PARTY, outcome="adopted")["total"] == 0
    assert listed(client, mp=1)["outcomes"] == {"not_recorded": 2}


def test_missing_submitters_are_reported_as_coverage(store, client):
    text(store, "XVP-1", "2025-03-01", [(None, "member")])
    text(store, "XVP-2", "2025-03-02", statement="blank", role="Seimo nariai")
    text(store, "XVP-3", "2025-03-03", statement="none")
    stage(store, "XVP-4", "2025-04-01", "Pateikimas")
    found = listed(client, party=PARTY)
    assert (found["total"], found["items"]) == (0, [])
    coverage = found["coverage"]
    keys = ("projects", "with_text", "named", "members_unnamed", "not_stated")
    assert [coverage[k] for k in keys] == [4, 3, 1, 1, 1]
    assert coverage["unmatched_signatures"] == 1
    assert coverage["last_text"] == "2025-03-03"
