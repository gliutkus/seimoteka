"""CI requires a working database so integration tests cannot silently skip."""

import os

import psycopg
import pytest

from ingest.config import DATABASE_URL


def pytest_sessionstart(session):
    if os.getenv("REQUIRE_DATABASE") == "1":
        try:
            with psycopg.connect(DATABASE_URL, connect_timeout=5) as conn:
                conn.execute("SELECT 1 FROM chunks LIMIT 0")
        except psycopg.Error as exc:
            raise pytest.UsageError("Required test database is unavailable") from exc


@pytest.fixture(autouse=True)
def no_classifier(monkeypatch):
    """No test downloads or runs the injection classifier; those about it put a
    scripted one in its place."""
    from rag import injection

    monkeypatch.setattr(injection, "ENABLED", False)


@pytest.fixture(autouse=True)
def voice_store(tmp_path_factory, monkeypatch):
    """No test reads or writes the real voice profile store."""
    from ingest.interviews import auto, profiles

    monkeypatch.setattr(profiles, "STORE", tmp_path_factory.mktemp("voices"))
    auto._to_check.cache_clear()  # tests share video ids, not their jobs
