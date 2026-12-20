"""Faults found in the review of 2026-12-20, each as the test that showed it."""

import gzip
import json
import subprocess
import threading
import time
from argparse import Namespace
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

pytest.importorskip("fastapi")

from fastapi import HTTPException  # noqa: E402
from test_agent import db  # noqa: E402, F401
from test_api import client, new_conversation, served, until  # noqa: E402, F401
from test_injection import ATTACK  # noqa: E402

from api import app as api  # noqa: E402
from api import limits, parties, record, stats  # noqa: E402
from deploy import publish  # noqa: E402
from ingest import http, seimas, stenograms  # noqa: E402
from ingest.interviews import jobs, worker  # noqa: E402
from rag import agent as bot  # noqa: E402
from rag import injection, toolkit  # noqa: E402

# ------------------------------------------------------------------ turns


def test_open_streams_leave_the_site_answering(served, monkeypatch):  # noqa: F811
    monkeypatch.setattr(limits, "CONCURRENT_TURNS", 0)
    monkeypatch.setattr(limits, "QUESTIONS_PER_HOUR", 0)
    monkeypatch.setattr(limits, "questions", limits.Window(0))
    monkeypatch.setattr(limits, "conversations", limits.Window(0))
    base = str(served.base_url)
    import httpx

    def read(conversation_id):
        url = f"{base}/api/conversations/{conversation_id}/turns"
        httpx.post(url, json={"question": "Kaip?"}, timeout=30)

    conversations = [new_conversation(served) for _ in range(45)]
    threads = [threading.Thread(target=read, args=(c,)) for c in conversations]
    for thread in threads:
        thread.start()
    try:
        until(lambda: len(api._ANSWERING) == 45)
        assert served.get("/api/health", timeout=3).status_code == 200
    finally:
        served.go.set()
        for thread in threads:
            thread.join(20)


def test_only_so_many_turns_run_at_once(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(limits, "CONCURRENT_TURNS", 1)
    busy = uuid4()
    limits.claim(busy)
    url = f"/api/conversations/{new_conversation(client)}/turns"
    try:
        refused = client.post(url, json={"question": "Kaip?"})
        assert (refused.status_code, refused.json()["detail"]) == (503, "too_busy")
    finally:
        limits.release(busy)
    assert client.post(url, json={"question": "Kaip?"}).status_code == 200


def test_turns_still_running_count_towards_the_daily_ceiling(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(limits, "DAILY_COST_USD", 0.03)
    monkeypatch.setattr(limits, "TURN_COST_USD", 0.02)
    first, second, third = uuid4(), uuid4(), uuid4()
    limits.daily_cost(client.db, first)
    limits.daily_cost(client.db, second)
    with pytest.raises(HTTPException) as refused:
        limits.daily_cost(client.db, third)
    assert refused.value.detail == "daily_limit"
    limits.release(first)
    limits.daily_cost(client.db, third)
    limits.release(second)
    limits.release(third)
    assert not limits._reserved


def test_an_ended_turn_holds_no_money(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(limits, "DAILY_COST_USD", 1.0)
    url = f"/api/conversations/{new_conversation(client)}/turns"
    client.post(url, json={"question": "Kaip balsavo Rima Baškienė?"})
    client.post(url, json={"question": "   "})  # refused
    assert not limits._reserved and not limits._running


def test_an_ipv6_network_is_one_address():
    def request(host):
        return Namespace(client=Namespace(host=host))

    one = api.address(request("2001:db8:1:2::1"))
    assert one == api.address(request("2001:db8:1:2:ffff::9"))
    assert one != api.address(request("2001:db8:1:3::1"))
    assert api.address(request("::ffff:192.0.2.7")) == "192.0.2.7"
    assert api.address(request("192.0.2.7")) == "192.0.2.7"
    assert api.address(request("testclient")) == "testclient"


# ------------------------------------------------------------------ vote tools


def tool(conn, name, **args):
    [found] = [t for t in toolkit.make_tools(conn) if t.name == name]
    return json.loads(found.invoke(args))


def another_vote(conn):
    columns = (
        "term_id, question, kind, formulation_a, formulation_b, total_voted, "
        "total_for, total_against, total_abstain, total_members, source_url, page_url"
    )
    conn.execute(
        f"INSERT INTO votes (id, voted_at, {columns}) "
        f"SELECT -2, '2025-09-12T10:00:00Z', {columns} FROM votes WHERE id = -1"
    )
    conn.execute(
        "INSERT INTO mp_votes (vote_id, mp_id, choice, fraction_abbrev) "
        "SELECT -2, mp_id, 'nebalsavo', fraction_abbrev FROM mp_votes"
    )


def test_a_cut_record_says_how_many_votes_there_are(db):  # noqa: F811
    another_vote(db)
    everything = tool(db, "voting_record", mp="Rima Baškienė", limit=50)
    total = len(everything["votes"])
    assert total > 1 and everything["found"] == total
    assert "votes_note" not in everything
    assert sum(everything["choice_counts"].values()) == total

    cut = tool(db, "voting_record", mp="Rima Baškienė", limit=1)
    assert (len(cut["votes"]), cut["found"]) == (1, total)
    assert cut["choice_counts"] == everything["choice_counts"]
    assert str(total) in cut["votes_note"]


def test_a_cut_list_of_votes_says_how_many_there_are(db):  # noqa: F811
    another_vote(db)
    everything = tool(db, "find_votes", since="2024-01-01", limit=50)
    cut = tool(db, "find_votes", since="2024-01-01", limit=1)
    assert everything["found"] == len(everything["votes"]) == cut["found"] > 1
    assert "votes_note" in cut and "votes_note" not in everything


# ------------------------------------------------------------------ interviews

VIDEO = "AAAAAAAAAAA"


@pytest.fixture
def job(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOBS", tmp_path / "interviews")
    people = [{"name": "Pirmas", "mp_id": None}]
    return jobs.start(f"https://youtu.be/{VIDEO}", people, launch_worker=False)


def test_a_job_waiting_for_another_is_not_given_up(job, monkeypatch):
    reached = []

    @contextmanager
    def held(path, job, waiting):
        waited = jobs.read_job(VIDEO)
        long_ago = datetime.now(UTC) - timedelta(seconds=jobs.STALE_START + 1)
        waited["updated_at"] = long_ago.isoformat()
        reached.append(jobs.refresh(waited)["state"])
        raise RuntimeError("stop here")
        yield

    monkeypatch.setattr(jobs, "held", held)
    worker.run(VIDEO)
    assert reached == ["queued"]


def test_a_worker_whose_job_was_taken_over_leaves_it_alone(job, monkeypatch):
    @contextmanager
    def held(path, job, waiting):
        taken = jobs.read_job(VIDEO)
        jobs.update(taken, pid=1, participants=[{"name": "Antras", "mp_id": None}])
        yield

    monkeypatch.setattr(jobs, "held", held)
    monkeypatch.setattr(worker.audio, "fetch_info", lambda url: pytest.fail("ran"))
    worker.run(VIDEO)
    left = jobs.read_job(VIDEO)
    assert (left["state"], left["pid"]) == ("queued", 1)
    assert left["participants"][0]["name"] == "Antras"


# ------------------------------------------------------------------ statistics


def test_an_absurd_item_does_not_break_the_statistics(client):  # noqa: F811
    for page in ("vote", "mp"):
        client.db.execute(
            "INSERT INTO page_views (id, page, item, phone) VALUES (%s, %s, %s, false)",
            (uuid4(), page, "9" * 30),
        )
    assert len(stats.collect(client.db, 7).items) == 2
    with pytest.raises(ValueError):
        stats.View(id=uuid4(), page="vote", item="-" + "9" * 30)


# ------------------------------------------------------------------ publish


def test_a_truncated_file_is_not_reported_as_published(tmp_path, monkeypatch):
    whole = gzip.compress(b"SELECT 1;\n" * 50_000 + bytes(range(256)) * 400)
    file = tmp_path / "publish.sql.gz"
    file.write_bytes(whole[: len(whole) // 2])
    monkeypatch.setattr(publish, "PSQL", "cat")
    with pytest.raises(subprocess.CalledProcessError):
        publish.send("local", file)

    # Over SSH: the command the server's login shell is given, run by a plain sh.
    real = subprocess.run
    (tmp_path / "there").mkdir()
    (tmp_path / "there" / "publish.sql.gz").write_bytes(file.read_bytes())

    def run(argv, **kwargs):
        if argv[0] == "rsync":
            return None
        return real(["sh", "-c", argv[2]], cwd=tmp_path, stdout=-3, **kwargs)

    monkeypatch.setattr(publish.subprocess, "run", run)
    with pytest.raises(subprocess.CalledProcessError):
        publish.send("host:there", file)


# ------------------------------------------------------------------ caches


def test_the_same_figures_asked_for_at_once_are_worked_out_once():
    cache = record.Cache(size=2, seconds=60)
    worked = []

    def slow():
        worked.append(1)
        time.sleep(0.1)
        return "rows"

    found = []
    threads = [
        threading.Thread(target=lambda: found.append(cache.get("key", slow)))
        for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert (found, worked) == (["rows"] * 8, [1])


def test_kept_figures_expire_and_are_bounded_and_a_failure_is_not_kept():
    now = [0.0]
    cache = record.Cache(size=2, seconds=60, clock=lambda: now[0])
    assert cache.get("a", lambda: 1) == 1
    assert cache.get("a", lambda: 2) == 1
    now[0] = 61  # a vote was corrected in the meantime
    assert cache.get("a", lambda: 2) == 2
    for key in "bcd":
        cache.get(key, lambda: 0)
    assert len(cache.kept) == 2

    def broken():
        raise RuntimeError("down")

    with pytest.raises(RuntimeError):
        cache.get("e", broken)
    assert cache.get("e", lambda: 5) == 5


def test_new_filters_for_the_pairs_are_limited_and_kept_ones_are_not(monkeypatch):
    monkeypatch.setattr(parties, "new_pairs", limits.Window(1))
    monkeypatch.setattr(parties, "_PAIRS", record.Cache(size=10, seconds=60))
    monkeypatch.setattr(record, "_votes_state", lambda conn: (1,))
    monkeypatch.setattr(record, "dicts", lambda *args: [])
    assert parties.pairs(None, {"q": "a"}, "1.1.1.1") == []
    assert parties.pairs(None, {"q": "a"}, "1.1.1.1") == []
    with pytest.raises(HTTPException) as refused:
        parties.pairs(None, {"q": "b"}, "1.1.1.1")
    assert refused.value.status_code == 429


# ------------------------------------------------------------------ classifier


def test_a_classifier_that_failed_to_load_is_tried_again_later(monkeypatch):
    working = []

    def score(self, text):
        if not working:
            raise OSError("no network")
        return 0.99

    monkeypatch.setattr(injection, "ENABLED", True)
    monkeypatch.setattr(injection, "_classifier", None)
    monkeypatch.setattr(injection, "_retry_at", None)
    monkeypatch.setattr(injection.Classifier, "score", score)
    assert injection.attempt(ATTACK) is False
    working.append(1)
    assert injection.attempt(ATTACK) is False  # not tried for every question
    monkeypatch.setattr(injection, "_retry_at", 0.0)  # the wait is over
    injection.loaded()  # loads beside the turn, which does not wait
    until(lambda: injection._classifier is not None)
    assert injection.attempt(ATTACK) is True


# ------------------------------------------------------------------ dates, harvests


def test_today_is_the_day_in_vilnius(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 19, 22, 30, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(bot, "datetime", Clock)
    assert bot.today_in_vilnius().isoformat() == "2026-12-20"


def test_an_error_page_is_not_kept_as_a_stenogram(tmp_path, monkeypatch):
    sitting = {
        "stenogram_url": "https://e-seimas.lrs.lt/portal/legalAct/lt/TAK/x",
        "starts_at": datetime(2025, 1, 1, tzinfo=UTC),
    }
    monkeypatch.setattr(stenograms, "stenogram_sittings", lambda: [sitting])
    monkeypatch.setattr(stenograms, "LOCK", tmp_path / "lock")
    monkeypatch.setattr(stenograms, "STATUS", tmp_path / "status.json")
    monkeypatch.setattr(http, "CACHE_DIR", tmp_path)
    page = Namespace(text="<html><body>Klaida</body></html>", encoding="utf-8")
    monkeypatch.setattr(http, "_get", lambda *args: page)
    stenograms.harvest(Namespace())
    assert not list(Path(tmp_path).glob("*.html"))
    assert json.loads((tmp_path / "status.json").read_text())["failed"] == 1


def test_a_harvest_asks_again_only_for_recent_votes_and_the_edge():
    today = datetime.now(seimas.VILNIUS).date()
    days = {-1: 400, -2: 300, -3: 200, -5: 10, -6: 1}  # -4 is a hole
    asked = []

    class Source(seimas.Harvest):
        def get(self, url, *, force=False, **kwargs):
            vote_id = int(url)
            if force:
                asked.append(vote_id)
            if vote_id not in days and vote_id != -7:
                return "<x/>"
            held = today - timedelta(days=days.get(vote_id, 0))
            return f'<x><BendriBalsavimoRezultatai balsavimo_laikas="{held}"/></x>'

    last = seimas.newest_vote(Source(), -6, first=-1, url=str)
    assert last == -7
    assert asked == list(range(-4, -7 - seimas.EDGE_MISSES - 1, -1))
