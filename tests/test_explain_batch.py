from datetime import date

import psycopg
import pytest

from rag import explain_batch as batch


@pytest.fixture
def db():
    try:
        conn = psycopg.connect(batch.explain.DATABASE_URL, autocommit=True)
    except psycopg.OperationalError:
        pytest.skip("PostgreSQL unavailable")
    with conn:
        conn.execute("""
            CREATE TEMP TABLE votes (
                id bigint primary key, voted_at timestamptz,
                has_individual_results boolean
            );
            CREATE TEMP TABLE vote_explanations (
                vote_id bigint primary key, content jsonb, model text, checker text
            );
            INSERT INTO votes VALUES
                (1, '2026-12-14 21:59Z', true),
                (2, '2026-12-14 22:00Z', true),
                (3, '2026-12-19 21:59Z', true),
                (4, '2026-12-19 22:00Z', true),
                (5, '2026-12-18 10:00Z', false),
                (6, '2026-12-18 10:00Z', true);
            INSERT INTO vote_explanations VALUES (6, '{}', 'existing', 'existing');
        """)
        yield conn


def test_window_preview_resume_and_failed_checks(db, monkeypatch):
    attempted = []

    def write(conn, vote_id):
        attempted.append(vote_id)
        return {"summary": "ok" if vote_id == 2 else None, "usage": {"cost_usd": 0.01}}

    monkeypatch.setattr(batch.explain, "explain", write)
    window = dict(through=date(2026, 12, 19), days=5, limit=None)
    assert batch.run(db, **window, apply=False) == 0
    assert not attempted
    assert batch.run(db, **window, apply=True) == 1
    assert attempted == [3, 2]
    assert batch.run(db, **window, apply=True) == 1
    assert attempted == [3, 2, 3]
    assert db.execute(
        "SELECT vote_id FROM vote_explanations ORDER BY 1"
    ).fetchall() == [(2,), (6,)]


def test_concurrent_save_wins_and_limit_is_respected(db, monkeypatch):
    def write(conn, vote_id):
        conn.execute(
            "INSERT INTO vote_explanations VALUES (%s, '{}', 'reviewed', 'x')",
            (vote_id,),
        )
        return {"summary": "ok", "usage": {"cost_usd": 0.01}}

    monkeypatch.setattr(batch.explain, "explain", write)
    batch.run(db, through=date(2026, 12, 19), days=5, limit=1, apply=True)
    assert db.execute(
        "SELECT model FROM vote_explanations WHERE vote_id=3"
    ).fetchone() == ("reviewed",)
    assert db.execute("SELECT count(*) FROM vote_explanations").fetchone() == (2,)
