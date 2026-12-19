"""The promise tracker: pairing in SQL, and what the API reads from the pairs."""

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from api import app as api
from ingest.config import DATABASE_URL, EMBEDDING_DIM
from rag import promises as pairing

SCHEMA = Path(__file__).parents[1] / "db" / "schema.sql"
PLEDGE = "Sumažinsime alkoholio prieinamumą jaunimui."
OTHER = "Stiprinsime Lietuvos teatrus ir muziejus."
PARTY, RIVAL = "Pirmoji partija", "Antroji partija"


def axis(*ones: int) -> str:
    return (
        "["
        + ",".join("1" if i in ones else "0.001" for i in range(EMBEDDING_DIM))
        + "]"
    )


def programme(number, party, *texts):
    return SimpleNamespace(
        number=number, party=party, page=number, units=[(None, t, None) for t in texts]
    )


def embedder(texts):
    vectors = {PLEDGE: 0, OTHER: 1}
    return [[float(i == vectors[t]) for i in range(EMBEDDING_DIM)] for t in texts]


def add_bill(conn, number, title, body, vector, section="1 straipsnis."):
    """One version of a bill, as rag.load stores it: title, heading, then text."""
    (document,) = conn.execute(
        "INSERT INTO documents (doc_type, title, source_url, doc_date) "
        "VALUES ('bill', %s, %s, '2026-09-10') RETURNING id",
        (title, f"https://e-seimas.lrs.lt/{number}"),
    ).fetchone()
    conn.execute(
        "INSERT INTO chunks (document_id, ordinal, content, doc_type, bill_number, "
        "section, doc_date, embedding) "
        "VALUES (%s, 0, %s, 'bill', %s, %s, '2026-09-10', %s::vector)",
        (document, f"{title}\n{section}\n{body}", number, section, vector),
    )


@pytest.fixture
def db():
    try:
        conn = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=2)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable")
    schema = f"test_{uuid4().hex[:8]}"
    try:
        conn.execute(f"CREATE SCHEMA {schema}")
        conn.execute(f"SET search_path TO {schema}, public")
        conn.execute(SCHEMA.read_text("utf-8"))  # its own copy of every table
        conn.execute("INSERT INTO terms (id, label) VALUES (10, 'X')")
        yield conn
    finally:
        conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        conn.close()


@pytest.fixture
def paired(db):
    """Two lists with the same pledge, one bill about it, and unrelated bills."""
    add_bill(
        db,
        "XVP-1(2)",
        "Alkoholio kontrolės įstatymo projektas",
        "Alkoholio prieinamumas jaunimui mažinamas, pardavimo laikas trumpinamas.",
        axis(0),
    )
    for i in range(60):
        add_bill(
            db,
            f"XVP-{100 + i}",
            f"Kelių priežiūros {i} įstatymo projektas",
            f"Kelių priežiūra finansuojama {i} dalimis.",
            axis(10 + i),
        )
    db.execute("INSERT INTO corpus_stats (chunks, avg_lexemes) VALUES (61, 8)")
    db.execute(
        "INSERT INTO lexeme_stats (word, ndoc) "
        "SELECT word, ndoc FROM ts_stat('SELECT tsv FROM chunks')"
    )
    pairing.store_programmes(
        db,
        [programme(1, PARTY, PLEDGE, OTHER), programme(2, RIVAL, PLEDGE)],
        embedder,
    )
    with db.transaction():
        pairing.store_matches(db, pairing.find(db))
    return db


@pytest.fixture
def client(paired):
    def connection():
        yield paired

    api.app.dependency_overrides[api.connection] = connection
    with TestClient(api.app) as client:
        yield client
    api.app.dependency_overrides.clear()


def add_vote(conn, vote_id, formulation, choices, day=1, bill="XVP-1(2)", **more):
    row = {
        "id": vote_id,
        "term_id": 10,
        "voted_at": datetime(2026, 5, day, 10, 0, tzinfo=UTC),
        "question": "Klausimas",
        "formulation": formulation,
        "bill_number": bill,
        "total_voted": 2,
        "total_for": 2,
        "total_against": 0,
        "total_abstain": 0,
        "total_members": 141,
        "source_url": "x",
        "page_url": f"https://www.lrs.lt/{vote_id}",
        **more,
    }
    conn.execute(
        f"INSERT INTO votes ({', '.join(row)}) "
        f"VALUES ({', '.join(f'%({k})s' for k in row)})",
        row,
    )
    for mp_id, choice in choices.items():
        conn.execute(
            "INSERT INTO mp_votes (vote_id, mp_id, choice) VALUES (%s, %s, %s)",
            (vote_id, mp_id, choice),
        )


def add_members(conn):
    """Two MPs the first list nominated, two the second did."""
    for mp_id, party in ((1, PARTY), (2, PARTY), (3, RIVAL), (4, RIVAL)):
        conn.execute(
            "INSERT INTO mps (id, term_id, first_name, last_name, nominated_by, "
            "date_from) VALUES (%s, 10, 'Vardas', %s, %s, '2024-11-14')",
            (mp_id, f"Pavardė{mp_id}", party),
        )


def test_sentences_drop_fragments_too_short_to_search():
    assert pairing.sentences_of("Siekti taikos. Mažinsime mokesčius šeimoms.") == [
        "Mažinsime mokesčius šeimoms."
    ]


def test_excerpt_leaves_out_the_title_and_heading():
    text = "Įstatymo projektas\n1 straipsnis.\nPirma  eilutė.\nAntra."
    assert pairing.excerpt_of(text, "1 straipsnis.") == "Pirma eilutė. Antra."


def test_the_same_pledge_finds_the_same_bill_for_every_list(paired):
    rows = paired.execute(
        "SELECT list_no, bill, bill_number, similarity FROM promise_matches ORDER BY 1"
    ).fetchall()
    assert [r[:3] for r in rows] == [(1, "XVP-1", "XVP-1(2)"), (2, "XVP-1", "XVP-1(2)")]
    assert rows[0][3] == pytest.approx(rows[1][3])


def test_a_found_pair_is_unreviewed_until_a_person_says_otherwise(paired, client):
    states = paired.execute(
        "SELECT DISTINCT related, reviewed_on, reviewed_by FROM promise_matches"
    ).fetchall()
    assert states == [(None, None, None)]
    (bill,) = client.get("/api/promises/1").json()["passages"][0]["bills"]
    assert bill["reviewed"] is False
    with pytest.raises(psycopg.errors.CheckViolation):
        paired.execute("UPDATE promise_matches SET related = true")


def test_checks_survive_a_new_search_and_a_wrong_pair_is_hidden(
    paired, client, tmp_path
):
    reviews = tmp_path / "reviews.json"
    entry = (
        '{"list": %d, "passage": "Sumažinsime alkoholio", "bill_number": "XVP-1(2)", '
        '"section": "1 straipsnis.", "quote": "trumpinamas", '
        '"related": %s, "reviewed_on": "2026-12-19", '
        '"reviewed_by": "x", "note_lt": "pastaba", "note_en": "note"}'
    )
    reviews.write_text(f"[{entry % (1, 'true')}, {entry % (2, 'false')}]", "utf-8")
    for _ in range(2):  # as two loads, one after the other
        with paired.transaction():
            pairing.store_matches(paired, pairing.find(paired))
            pairing.apply_reviews(paired, reviews)
    (bill,) = client.get("/api/promises/1").json()["passages"][0]["bills"]
    assert (bill["reviewed"], bill["note_en"]) == (True, "note")
    assert client.get("/api/promises/2").json()["passages"][0]["bills"] == []


def test_a_check_that_no_longer_fits_the_programme_stops_the_load(paired, tmp_path):
    reviews = tmp_path / "reviews.json"
    reviews.write_text(
        '[{"list": 1, "passage": "Nėra tokio sakinio", "bill_number": "XVP-1(2)", '
        '"section": "1", "quote": "", "related": true, "reviewed_on": "2026-12-19", '
        '"reviewed_by": "x", "note_lt": null, "note_en": null}]',
        "utf-8",
    )
    with pytest.raises(SystemExit, match="nothing found"):
        pairing.apply_reviews(paired, reviews)


def test_the_shipped_checks_are_only_the_two_pension_examples():
    import json

    shipped = json.loads(pairing.REVIEWS.read_text("utf-8"))
    assert [(r["list"], r["bill_number"]) for r in shipped] == [
        (3, "XVP-374(3)"),
        (11, "XVP-374(3)"),
    ]


def test_votes_for_and_against_are_counted_by_nominating_list(paired, client):
    add_members(paired)
    adoption = "dėl šio įstatymo priėmimo"
    add_vote(
        paired, -1, adoption, {1: "uz", 2: "nebalsavo", 3: "pries", 4: "susilaike"}
    )
    # an earlier version of the bill is the same bill; another bill is not
    add_vote(paired, -2, "dėl pritarimo po pateikimo", {1: "pries"}, 2, "XVP-1")
    add_vote(paired, -3, adoption, {1: "uz"}, 3, "XVP-12")
    add_vote(paired, -4, adoption, {}, 4, total_voted=0)

    def counts(list_no):
        (bill,) = client.get(f"/api/promises/{list_no}").json()["passages"][0]["bills"]
        keys = ("uz", "pries", "susilaike", "nebalsavo")
        return {v["vote_id"]: tuple(v[k] for k in keys) for v in bill["votes"]}

    assert counts(1) == {-2: (0, 1, 0, 0), -1: (1, 0, 0, 1)}
    assert counts(2) == {-2: (0, 0, 0, 0), -1: (0, 1, 1, 0)}


def test_a_vote_to_reject_is_not_a_vote_on_the_bill(paired, client):
    expected = {}
    for i, (motion, formulation, a, b) in enumerate(
        (
            ("bill", "dėl šio įstatymo priėmimo", None, None),
            ("bill", "dėl pritarimo po svarstymo", None, None),
            ("reject", "dėl komiteto siūlymo atmesti šį projektą", None, None),
            ("reject", None, "grąžinti tobulinti", "projektą atmesti"),
            ("other", "dėl 2 straipsnio", None, None),
            ("other", "dėl pasiūlymo taikyti skubos tvarką", None, None),
        ),
        1,
    ):
        add_vote(paired, -i, formulation, {}, formulation_a=a, formulation_b=b)
        expected[-i] = motion
    (bill,) = client.get("/api/promises/1").json()["passages"][0]["bills"]
    assert {v["vote_id"]: v["motion"] for v in bill["votes"]} == expected


def test_gaps_are_kept_apart(paired, client):
    body = client.get("/api/promises/1").json()
    assert body["bill_texts_until"] == "2026-09-10"
    assert body["nominees"] == 0
    assert [len(p["bills"]) for p in body["passages"]] == [1, 0]  # searched, none
    assert body["passages"][0]["bills"][0]["votes"] == []
    assert client.get("/api/promises/9").status_code == 404  # never loaded
