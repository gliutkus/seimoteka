"""deploy/publish.py between two small databases made for the test."""

import io
import shutil
import subprocess

import psycopg
import pytest
from psycopg import conninfo

from deploy import publish
from ingest.config import DATABASE_URL

pytestmark = pytest.mark.skipif(not shutil.which("psql"), reason="needs psql")

SEED = """
INSERT INTO terms (id, label) VALUES (10, 'term');
INSERT INTO mps (id, term_id, first_name, last_name, date_from)
    VALUES (1, 10, 'Vardas', E'Pavar\\\\de\\t\\n', '2024-11-14');
INSERT INTO documents (id, doc_type, title, source_url) VALUES
    (1, 'stenogram', 'one', 'u1'), (2, 'stenogram', 'two', 'u2');
INSERT INTO chunks (id, document_id, ordinal, content) VALUES
    (1, 1, 0, 'pirmas'), (2, 2, 0, 'antras');
"""


def url(name: str) -> str:
    return conninfo.make_conninfo(DATABASE_URL, dbname=name)


def load(name: str, script: bytes) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", url(name)],
        input=script,
        capture_output=True,
        check=False,
    )


@pytest.fixture
def databases():
    """A local database with a small record, and a server's with only the schema."""
    names = ("publish_test_local", "publish_test_server")
    schema = (publish.ROOT / "db" / "schema.sql").read_bytes()
    try:
        admin = psycopg.connect(DATABASE_URL, autocommit=True)
    except psycopg.OperationalError:
        pytest.skip("no database")
    with admin:
        for name in names:
            admin.execute(f"DROP DATABASE IF EXISTS {name}")
            admin.execute(f"CREATE DATABASE {name}")
        try:
            for name in names:
                done = load(name, schema)
                assert done.returncode == 0, done.stderr
            assert load(names[0], SEED.encode()).returncode == 0
            yield names
        finally:
            for name in names:
                admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


def script(name: str) -> bytes:
    out = io.BytesIO()
    with psycopg.connect(url(name)) as conn:
        publish.write(conn, out)
    return out.getvalue()


def rows(name: str, query: str) -> list[tuple]:
    with psycopg.connect(url(name)) as conn:
        return conn.execute(query).fetchall()


def run(name: str, query: str) -> None:
    with psycopg.connect(url(name)) as conn:
        conn.execute(query)


CHUNKS = "SELECT id, content, tsv::text, xmin::text FROM chunks ORDER BY id"


def test_publish_copies_the_record_and_keeps_the_users(databases):
    local, server = databases
    run(server, "INSERT INTO conversations (id) VALUES (gen_random_uuid())")
    run(local, "INSERT INTO conversations (id) VALUES (gen_random_uuid())")
    mine = rows(server, "SELECT id FROM conversations")

    done = load(server, script(local))
    assert done.returncode == 0, done.stderr
    assert rows(server, "SELECT last_name FROM mps") == [("Pavar\\de\t\n",)]
    first = rows(server, CHUNKS)
    assert [r[1] for r in first] == ["pirmas", "antras"]
    assert all(r[2] for r in first)  # the generated column is filled in
    vector_indexes = "SELECT 1 FROM pg_indexes WHERE indexdef LIKE '%hnsw%'"
    assert rows(server, vector_indexes) == []  # search is exact (docs/decisions.md)

    # A change, an addition and a removal arrive; an equal row is not rewritten.
    run(
        local,
        "UPDATE chunks SET content = 'pakeistas' WHERE id = 2;"
        "INSERT INTO chunks (id, document_id, ordinal, content)"
        " SELECT i, 1, i, 'naujas' FROM generate_series(3, 5) i",
    )
    assert load(server, script(local)).returncode == 0
    second = rows(server, CHUNKS)
    assert second[0] == first[0]
    assert [r[1] for r in second] == ["pirmas", "pakeistas"] + ["naujas"] * 3
    assert rows(server, "SELECT id FROM conversations") == mine


def test_a_cut_or_shrunken_publish_changes_nothing(databases):
    local, server = databases
    assert load(server, script(local)).returncode == 0
    before = rows(server, CHUNKS)

    run(local, "UPDATE chunks SET content = 'pakeistas'")
    whole = script(local)
    load(server, whole[: whole.rindex(b"COMMIT;")])
    assert rows(server, CHUNKS) == before

    run(local, "DELETE FROM chunks WHERE id = 2")
    done = load(server, script(local))
    assert done.returncode != 0
    assert b"chunks would shrink" in done.stderr
    assert rows(server, CHUNKS) == before


def test_an_unlisted_table_stops_the_publish():
    publish.check_tables(set(publish.RECORD | publish.PRIVATE))
    with pytest.raises(SystemExit, match="secrets"):
        publish.check_tables(set(publish.RECORD | {"secrets"}))


def test_a_server_that_updates_itself_keeps_what_it_collected(databases):
    local, server = databases
    votes = (
        "INSERT INTO votes (id, term_id, voted_at, total_for, total_against, "
        "total_abstain, total_voted, total_members, source_url, page_url) "
        "VALUES (%d, 10, now(), 0, 0, 0, 0, 0, 'v', 'p');"
    )
    explained = (
        "INSERT INTO vote_explanations (vote_id, content, model, checker, created_at) "
        "VALUES (%d, '{}', '%s', 'c', '%s');"
    )
    run(local, votes % 1 + explained % (1, "old", "2026-12-01"))
    assert load(server, script(local)).returncode == 0

    first = publish.FIRST_ID
    run(
        server,
        f"INSERT INTO dataset_meta (key, value) VALUES ('{publish.MARK}', 'yes');"
        "DELETE FROM documents WHERE id = 2;"  # a draft, replaced by its final text
        "INSERT INTO documents (id, doc_type, title, source_url) VALUES "
        f"({first}, 'stenogram', 'two, final', 'u2'), ({first + 1}, 'bill', 'b', 'u9');"
        "INSERT INTO chunks (id, document_id, ordinal, content) VALUES "
        f"({first}, {first}, 0, 'galutinis'), ({first + 1}, {first + 1}, 0, 'naujas');"
        "UPDATE vote_explanations SET model = 'newer', created_at = '2026-12-20';"
        + votes % 2
        + explained % (2, "server", "2026-12-20"),
    )
    # Meanwhile, here: an interview, and an explanation the server does not have.
    run(
        local,
        "INSERT INTO documents (id, doc_type, title, source_url) "
        "VALUES (3, 'youtube_interview', 'three', 'u3');"
        "INSERT INTO chunks (id, document_id, ordinal, content) "
        "VALUES (3, 3, 0, 'pokalbis');" + explained % (3, "local", "2026-12-02"),
    )
    done = load(server, script(local))
    assert done.returncode == 0, done.stderr
    assert rows(server, "SELECT id, title FROM documents ORDER BY id") == [
        (1, "one"),
        (3, "three"),
        (first, "two, final"),
        (first + 1, "b"),
    ]
    assert rows(server, "SELECT content FROM chunks ORDER BY id") == [
        ("pirmas",),
        ("pokalbis",),
        ("galutinis",),
        ("naujas",),
    ]
    assert rows(server, "SELECT id FROM votes ORDER BY id") == [(1,), (2,)]
    assert rows(
        server, "SELECT vote_id, model FROM vote_explanations ORDER BY vote_id"
    ) == [(1, "newer"), (2, "server"), (3, "local")]
    # A newer one written or reviewed here does replace the server's.
    run(
        local, "UPDATE vote_explanations SET reviewed_at = '2026-12-21' WHERE vote_id=1"
    )
    assert load(server, script(local)).returncode == 0
    assert rows(server, "SELECT model FROM vote_explanations WHERE vote_id = 1") == [
        ("old",)
    ]
