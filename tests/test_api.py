"""The API on the test schema, with the agent's real screens, tools and answer
checks and a scripted model in place of OpenRouter."""

import json
import threading
import time
from contextlib import contextmanager, nullcontext
from uuid import UUID

import httpx
import psycopg
import pytest

pytest.importorskip("fastapi")
uvicorn = pytest.importorskip("uvicorn")

from fastapi.testclient import TestClient  # noqa: E402
from test_agent import VOTE_ANSWER, agent_with, call, db  # noqa: E402, F401

from api import accounts, limits  # noqa: E402
from api import app as api  # noqa: E402
from ingest.config import DATABASE_URL  # noqa: E402
from rag import agent as bot  # noqa: E402
from rag import memory  # noqa: E402

QUESTION = "Kaip balsavo Rima Baškienė?"
ACCOUNT_TABLES = (
    "visitors",
    "user_sessions",
    "login_codes",
    "page_views",
    "counters",
    "answer_feedback",
)


@pytest.fixture
def client(db, monkeypatch):  # noqa: F811
    # Fresh counters for each test: they are per process.
    monkeypatch.setattr(
        accounts,
        "free",
        limits.Window(accounts.FREE_PER_ADDRESS_PER_DAY, span=accounts.DAY),
    )
    monkeypatch.setattr(limits, "questions", limits.Window(limits.QUESTIONS_PER_HOUR))
    monkeypatch.setattr(
        limits, "conversations", limits.Window(limits.CONVERSATIONS_PER_HOUR)
    )
    for table in ("conversations", "conversation_turns", *ACCOUNT_TABLES):
        db.execute(f"CREATE TABLE {table} (LIKE public.{table} INCLUDING ALL)")
    db.execute(
        "ALTER TABLE conversation_turns ADD FOREIGN KEY (conversation_id) "
        "REFERENCES conversations (id) ON DELETE CASCADE"
    )

    api.app.dependency_overrides[api.connections] = lambda: lambda: nullcontext(db)
    with TestClient(api.app) as client:
        client.db = db
        client.seen = []  # (history, resolved) each turn was given
        client.script = [call("voting_record", mp="Rima Baškienė"), VOTE_ANSWER]
        api.app.dependency_overrides[api.runner] = lambda: scripted(client)
        yield client
    api.app.dependency_overrides.clear()


def scripted(client):
    def run(conn, history, question, resolved):
        client.seen.append((history, resolved))
        agent = agent_with(conn, *client.script)
        return bot.run(
            agent,
            history,
            question,
            conn,
            stream_answers=True,
            earlier=memory.note(resolved),
        )

    return run


def events_of(response) -> list[dict]:
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]


def ask(client, conversation_id, question=QUESTION) -> list[dict]:
    url = f"/api/conversations/{conversation_id}/turns"
    return events_of(client.post(url, json={"question": question}))


def new_conversation(client) -> str:
    response = client.post("/api/conversations")
    assert response.status_code == 201
    return response.json()["id"]


def test_a_turn_is_streamed_saved_and_logged(client):
    conversation = new_conversation(client)
    events = ask(client, conversation)
    kinds = [e["type"] for e in events]
    assert kinds[0] == "turn"
    assert kinds[-2:] == ["answer", "sources"]
    assert {"tool_call", "tool_result"} <= set(kinds)
    answer, sources = events[-2:]
    assert answer["text"] == VOTE_ANSWER
    assert answer["usage"]["model_calls"] == 2
    [source] = sources["items"]
    assert source["url"] == "https://www.lrs.lt/balsavimas/-1"
    assert source["label"].startswith("Balsavimas ")

    saved = client.get(f"/api/conversations/{conversation}").json()
    [turn] = saved["turns"]
    assert turn["id"] == events[0]["id"]
    assert (turn["question"], turn["answer"], turn["error"]) == (
        QUESTION,
        VOTE_ANSWER,
        None,
    )
    # previews only stand in for the answer while it is written
    assert [e["type"] for e in turn["events"]] == ["tool_call", "tool_result"]
    assert turn["sources"] == sources["items"]
    assert client.get(f"/api/turns/{turn['id']}").json() == turn
    [(logged,)] = client.db.execute("SELECT question FROM query_log").fetchall()
    assert logged == QUESTION


def test_a_follow_up_reads_earlier_turns_from_the_server(client):
    conversation = new_conversation(client)
    ask(client, conversation)
    ask(client, conversation, "O kaip ji balsavo vėliau?")
    first, second = client.seen
    assert first == ([], {})
    history, resolved = second
    assert history == [
        {"role": "user", "content": QUESTION},
        {"role": "assistant", "content": VOTE_ANSWER},
    ]
    assert resolved["mps"] == ["Rima Baškienė"]


def test_a_refused_question_is_kept_but_not_shown_to_the_model_again(client):
    conversation = new_conversation(client)
    events = ask(client, conversation, "Kas yra blogiausias Seimo narys?")
    assert [e["type"] for e in events] == ["turn", "guard", "answer", "sources"]
    ask(client, conversation)
    assert client.seen[-1][0] == []  # the refused turn is not history
    turns = client.get(f"/api/conversations/{conversation}").json()["turns"]
    assert len(turns) == 2


def test_a_failed_turn_says_so_without_details_and_is_not_history(client):
    def broken(conn, history, question, resolved):
        client.seen.append((history, resolved))
        yield {"type": "plan", "route": "votes", "parts": [question]}
        raise RuntimeError("provider said: secret detail")

    api.app.dependency_overrides[api.runner] = lambda: broken
    conversation = new_conversation(client)
    events = ask(client, conversation)
    assert events[-1] == {"type": "error", "message": api.PUBLIC_ERROR}
    assert "secret" not in json.dumps(events)

    [turn] = client.get(f"/api/conversations/{conversation}").json()["turns"]
    assert turn["error"] == api.PUBLIC_ERROR
    [(stored,)] = client.db.execute("SELECT error FROM conversation_turns").fetchall()
    assert "secret detail" in stored  # for the operator
    exported = client.get(f"/api/conversations/{conversation}/export").text
    assert "secret" not in exported
    # A failed turn is logged too, with what went wrong, for the operator.
    logged = client.db.execute("SELECT question, status, error FROM query_log")
    assert logged.fetchall() == [
        (QUESTION, "failed", "RuntimeError: provider said: secret detail")
    ]

    api.app.dependency_overrides[api.runner] = lambda: scripted(client)
    ask(client, conversation)
    assert client.seen[-1][0] == []


def test_an_event_of_an_unknown_shape_is_never_sent(client):
    def odd(conn, history, question, resolved):
        yield {"type": "tool_call", "name": "voting_record"}  # no args
        yield {"type": "answer", "text": "neturėtų pasiekti", "usage": {}}

    api.app.dependency_overrides[api.runner] = lambda: odd
    events = ask(client, new_conversation(client))
    assert [e["type"] for e in events] == ["turn", "error"]


def test_bad_requests_get_a_status_before_any_stream(client):
    missing = "00000000-0000-0000-0000-000000000000"
    url = f"/api/conversations/{missing}/turns"
    assert client.post(url, json={"question": QUESTION}).status_code == 404
    assert client.get(f"/api/conversations/{missing}").status_code == 404
    assert client.get(f"/api/turns/{missing}").status_code == 404
    url = f"/api/conversations/{new_conversation(client)}/turns"
    assert client.post(url, json={"question": "   "}).status_code == 422
    too_long = "a" * (bot.MAX_QUESTION + 1)
    assert client.post(url, json={"question": too_long}).status_code == 422
    assert client.seen == []


def test_a_conversation_downloads_with_its_sources(client):
    conversation = new_conversation(client)
    ask(client, conversation)
    url = f"/api/conversations/{conversation}/export"
    markdown = client.get(url)
    assert markdown.headers["content-disposition"].endswith('seimoteka.md"')
    assert "https://www.lrs.lt/balsavimas/-1" in markdown.text
    [turn] = client.get(url, params={"format": "json"}).json()
    assert turn["question"] == QUESTION
    assert "https://www.lrs.lt/balsavimas/-1" in turn["sources"]


def test_meta_and_health(client):
    meta = client.get("/api/meta").json()
    assert meta["max_question"] == bot.MAX_QUESTION
    assert meta["passages"] >= 1
    assert client.get("/api/health").json() == {"status": "ok"}


def test_questions_per_address_are_limited_before_anything_is_spent(
    client, monkeypatch
):
    monkeypatch.setattr(limits, "questions", limits.Window(1))
    conversation_id = new_conversation(client)
    ask(client, conversation_id)
    url = f"/api/conversations/{conversation_id}/turns"
    refused = client.post(url, json={"question": QUESTION})
    assert refused.status_code == 429
    assert refused.json()["detail"] == "too_many_questions"
    assert int(refused.headers["Retry-After"]) > 0
    assert len(client.seen) == 1  # the model was not called again
    saved = "SELECT count(*) FROM conversation_turns"
    assert client.db.execute(saved).fetchone() == (1,)


def test_new_conversations_per_address_are_limited(client, monkeypatch):
    monkeypatch.setattr(limits, "conversations", limits.Window(1))
    new_conversation(client)
    refused = client.post("/api/conversations")
    assert (refused.status_code, refused.json()["detail"]) == (
        429,
        "too_many_questions",
    )


def test_a_conversation_has_a_turn_limit(client, monkeypatch):
    monkeypatch.setattr(limits, "TURNS_PER_CONVERSATION", 1)
    conversation_id = new_conversation(client)
    ask(client, conversation_id)
    url = f"/api/conversations/{conversation_id}/turns"
    refused = client.post(url, json={"question": QUESTION})
    assert (refused.status_code, refused.json()["detail"]) == (429, "conversation_full")
    # Another conversation can still ask.
    assert ask(client, new_conversation(client))[-1]["type"] == "sources"


def test_the_daily_cost_ceiling_stops_new_turns(client, monkeypatch):
    monkeypatch.setattr(limits, "DAILY_COST_USD", 1.0)
    conversation_id = new_conversation(client)
    client.db.execute(
        "INSERT INTO conversation_turns (conversation_id, question, usage) "
        "VALUES (%s, 'earlier', '{\"cost_usd\": 1.25}')",
        (conversation_id,),
    )
    url = f"/api/conversations/{conversation_id}/turns"
    refused = client.post(url, json={"question": QUESTION})
    assert (refused.status_code, refused.json()["detail"]) == (503, "daily_limit")
    assert client.seen == []
    # A day later it no longer counts.
    client.db.execute(
        "UPDATE conversation_turns SET asked_at = now() - interval '25 hours'"
    )
    assert ask(client, conversation_id)[-1]["type"] == "sources"


def test_one_turn_at_a_time_in_a_conversation(client):
    conversation_id = new_conversation(client)
    limits.claim(UUID(conversation_id))  # as if a turn were streaming
    try:
        url = f"/api/conversations/{conversation_id}/turns"
        refused = client.post(url, json={"question": QUESTION})
        assert (refused.status_code, refused.json()["detail"]) == (409, "busy")
    finally:
        limits.release(UUID(conversation_id))
    # Released when a stream ends, so the next question is answered.
    ask(client, conversation_id)
    assert ask(client, conversation_id)[-1]["type"] == "sources"


def test_a_finished_answer_survives_a_failing_log(client):
    client.db.execute("DROP TABLE query_log")
    client.db.execute("CREATE TABLE query_log (nothing int)")
    conversation_id = new_conversation(client)
    assert ask(client, conversation_id)[-1]["type"] == "sources"
    assert ask(client, conversation_id)[-1]["type"] == "sources"


def test_a_failed_turn_keeps_what_it_cost(client):
    def broken(conn, history, question, resolved):
        cost = {**bot.new_usage(), "model_calls": 1, "cost_usd": 0.25}
        bot.add_usage(bot.new_usage(), cost, track_live=True)
        yield {"type": "plan", "route": "votes", "parts": [question]}
        raise RuntimeError("down")

    api.app.dependency_overrides[api.runner] = lambda: broken
    assert ask(client, new_conversation(client))[-1]["type"] == "error"
    assert limits.spent_today(client.db) == 0.25


def test_a_turn_that_cannot_be_saved_ends_and_lets_the_conversation_go(
    client, monkeypatch
):
    conversation_id = new_conversation(client)

    def no_room(*_):
        raise psycopg.OperationalError("disk full")

    with monkeypatch.context() as broken:
        broken.setattr(api, "save_turn", no_room)
        assert ask(client, conversation_id)[-1]["type"] == "error"
    assert ask(client, conversation_id)[-1]["type"] == "sources"


@pytest.fixture
def served(client, monkeypatch):
    """The API on a real port, with a connection for each request and each turn, and
    a scripted turn that pauses after its first event until `go` is set."""
    [(schema,)] = client.db.execute("SELECT current_schema()").fetchall()
    opened = []

    @contextmanager
    def connect():
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute(f"SET search_path TO {schema}, public")
            opened.append(conn)
            yield conn

    go = threading.Event()

    def slow(conn, history, question, resolved):
        client.seen.append((history, resolved))
        yield {"type": "plan", "route": "votes", "parts": [question]}
        assert go.wait(10)
        if "klaida" in question:
            raise RuntimeError("down")
        usage = {**bot.new_usage(), "model_calls": 2, "cost_usd": 0.25}
        yield {"type": "answer", "text": "Atsakymas.", "usage": usage}

    monkeypatch.setattr(accounts, "limited", lambda: True)
    monkeypatch.setattr(accounts, "free", limits.Window(100, span=accounts.DAY))
    api.app.dependency_overrides[api.connections] = lambda: connect
    api.app.dependency_overrides[api.runner] = lambda: slow
    config = uvicorn.Config(api.app, port=0, log_level="error", lifespan="off")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    until(lambda: server.started)
    port = server.servers[0].sockets[0].getsockname()[1]
    with httpx.Client(base_url=f"http://127.0.0.1:{port}") as browser:
        browser.go, browser.opened = go, opened
        yield browser
    go.set()
    server.should_exit = True
    thread.join(10)


def until(done, seconds: float = 10):
    deadline = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < deadline, "it did not happen in time"
        time.sleep(0.01)


def leave_mid_answer(browser, url: str, question: str) -> None:
    """Ask, read until the turn is under way, and close the connection."""
    with browser.stream("POST", url, json={"question": question}) as response:
        browser.cookies.update(response.cookies)
        for line in response.iter_lines():
            if '"plan"' in line:
                return


def free_used(client) -> int:
    return client.db.execute("SELECT sum(questions) FROM visitors").fetchone()[0]


def test_a_turn_whose_browser_left_is_finished_and_saved(client, served):
    conversation_id = new_conversation(served)
    url = f"/api/conversations/{conversation_id}/turns"
    leave_mid_answer(served, url, "Kaip?")
    # Still being answered: the next question waits, and nothing is saved yet.
    refused = served.post(url, json={"question": "O dabar?"})
    assert (refused.status_code, refused.json()["detail"]) == (409, "busy")
    saved = f"/api/conversations/{conversation_id}"
    assert served.get(saved).json()["turns"] == []

    served.go.set()
    until(lambda: not api._ANSWERING)
    [turn] = served.get(saved).json()["turns"]
    assert (turn["answer"], turn["error"]) == ("Atsakymas.", None)
    assert limits.spent_today(client.db) == 0.25  # the daily ceiling counts it
    assert free_used(client) == 1
    # The next question is answered, with that turn as its history.
    assert events_of(served.post(url, json={"question": "O dabar?"}))[-1]["type"] == (
        "sources"
    )
    assert [m["content"] for m in client.seen[-1][0]] == ["Kaip?", "Atsakymas."]
    until(lambda: all(conn.closed for conn in served.opened))


def test_a_failed_turn_whose_browser_left_gives_the_free_question_back(client, served):
    conversation_id = new_conversation(served)
    url = f"/api/conversations/{conversation_id}/turns"
    leave_mid_answer(served, url, "klaida")
    assert free_used(client) == 1
    served.go.set()
    until(lambda: not api._ANSWERING)
    assert free_used(client) == 0
    [turn] = served.get(f"/api/conversations/{conversation_id}").json()["turns"]
    assert (turn["answer"], turn["error"]) == ("", api.PUBLIC_ERROR)
    assert limits.claim(UUID(conversation_id)) is None
    limits.release(UUID(conversation_id))


def test_the_window_lets_an_address_ask_again_after_an_hour():
    now = [0.0]
    window = limits.Window(2, clock=lambda: now[0])
    assert window.take("a") is None and window.take("a") is None
    assert window.take("a") == 3601
    assert window.take("b") is None  # each address has its own count
    now[0] = 1800.0
    assert window.take("a") == 1801
    now[0] = 3600.0
    assert window.take("a") is None
    assert limits.Window(0).take("a") is None  # 0: no limit


def test_retention_deletes_what_users_typed_after_the_limit(client):
    from api import retention

    old, recent = new_conversation(client), new_conversation(client)
    store = client.db
    for conversation_id, age in ((old, 100), (recent, 100), (recent, 1)):
        store.execute(
            "INSERT INTO conversation_turns (conversation_id, question, asked_at) "
            "VALUES (%s, 'q', now() - make_interval(days => %s))",
            (conversation_id, age),
        )
    store.execute("UPDATE conversations SET created_at = now() - interval '100 days'")
    store.execute(
        "INSERT INTO query_log (question, asked_at) VALUES "
        "('old', now() - interval '100 days'), ('new', now())"
    )

    store.execute(
        "INSERT INTO visitors VALUES ('old', 3, now() - interval '100 days'), "
        "('new', 3, now())"
    )
    user = UUID(int=1)
    store.execute(
        "INSERT INTO user_sessions VALUES ('old', %s, now() - interval '1 minute'), "
        "('new', %s, now() + interval '1 day')",
        (user, user),
    )

    assert retention.purge(store, 90) == [2, 1, 1, 1, 0]
    kept = store.execute("SELECT id::text FROM conversations").fetchall()
    assert kept == [(recent,)]  # it still has a recent turn
    assert store.execute("SELECT count(*) FROM conversation_turns").fetchone() == (1,)
    assert store.execute("SELECT question FROM query_log").fetchall() == [("new",)]
    for table in ("visitors", "user_sessions"):
        kept = store.execute(f"SELECT token_hash FROM {table}").fetchall()
        assert kept == [(b"new",)]


@pytest.fixture
def record(client):
    """The test record plus what the MP pages read: a second vote, fraction
    membership, a chair's line and a finding."""
    store = client.db
    for table in ("mp_fractions", "mp_positions", "vote_explanations"):
        store.execute(f"CREATE TABLE {table} (LIKE public.{table} INCLUDING ALL)")
    store.execute(
        "INSERT INTO votes (id, term_id, voted_at, question, kind, result, "
        "total_voted, total_for, total_against, total_abstain, total_members, "
        "source_url, page_url) VALUES (-2, 10, '2025-09-12 10:00+00', "
        "'Kitas projektas', 'standard', 'pritarta', 3, 2, 1, 0, 141, 'x', "
        "'https://www.lrs.lt/balsavimas/-2')"
    )
    for mp_id, choice in ((1, "uz"), (2, "uz"), (3, "pries")):
        store.execute(
            "INSERT INTO mp_votes (vote_id, mp_id, choice, fraction_abbrev) "
            "VALUES (-2, %s, %s, 'DFVL')",
            (mp_id, choice),
        )
    store.execute(
        "INSERT INTO mp_fractions (mp_id, fraction_id, role, date_from) "
        "VALUES (3, 1, 'Frakcijos narė', '2024-11-14')"
    )
    store.execute(
        "INSERT INTO mp_positions (mp_id, body_id, body_name, role, date_from) "
        "VALUES (3, 9, 'Biudžeto ir finansų komitetas', 'Komiteto narė', "
        "'2024-11-19')"
    )
    store.execute(
        "INSERT INTO documents (id, doc_type, title, source_url) VALUES (5, "
        "'stenogram', 'Kitas posėdis', 'https://e-seimas.lrs.lt/stenograma/5')"
    )
    store.execute(
        "INSERT INTO chunks (id, document_id, ordinal, content, doc_type, "
        "speaker_mp_id, doc_date, section) VALUES (50, 5, 1, "
        "'PIRMININKĖ (R. BAŠKIENĖ, DFVL). Kitas klausimas.', 'stenogram', 3, "
        "'2026-01-01', 'Darbotvarkė')"
    )
    store.execute(
        "INSERT INTO documents (id, doc_type, title, doc_date, source_url) VALUES "
        "(6, 'ethics', 'Komisijos išvada', '2026-02-02', 'https://www.lrs.lt/isvada')"
    )
    store.execute("INSERT INTO document_subjects (document_id, mp_id) VALUES (6, 3)")
    return client


def test_a_vote_lists_every_member_and_each_fraction(record):
    vote = record.get("/api/votes/-1").json()
    assert (vote["result"], vote["kind"]) == ("pritarta formuluotei B", "alternative")
    choices = {m["name"]: m["choice"] for m in vote["members"]}
    assert choices == {
        "Aidas Gedvilas": "a",
        "Martynas Gedvilas": "b",
        "Rima Baškienė": "b",
    }
    assert vote["fractions"] == [
        {"fraction": "DFVL", "listed": 3, "choices": {"a": 1, "b": 2}}
    ]
    assert record.get("/api/votes/-99").status_code == 404


def test_a_vote_carries_its_explanation_once_written(record):
    assert record.get("/api/votes/-1").json()["explanation"] is None
    claim = {
        "lt": "Atmesta.",
        "en": "Rejected.",
        "quotes": [{"source": 0, "text": "B"}],
    }
    content = {
        "summary": claim,
        "voting_for": None,
        "voting_against": claim,
        **{part: [] for part in ("proposal", "effect", "next", "supporters")},
        "critics": [claim],
        "sources": [
            {"id": 0, "kind": "vote", "title": "T", "date": "2026-01-01", "url": "x"}
        ],
        "gaps": ["no_debate"],
        "dropped": [{"part": "effect", "lt": "x", "why": "y"}],
        "usage": {},
    }
    record.db.execute(
        "INSERT INTO vote_explanations (vote_id, content, model, checker) "
        "VALUES (-1, %s, 'm', 'c')",
        (json.dumps(content),),
    )
    shown = record.get("/api/votes/-1").json()["explanation"]
    assert shown["summary"] == claim and shown["gaps"] == ["no_debate"]
    assert shown["reviewed"] is False and len(shown["written_at"]) == 10
    # What the checks refused is kept in the store, not served.
    assert "dropped" not in shown and "usage" not in shown


def test_an_mp_card_compares_with_the_other_members_of_their_fraction(record):
    card = record.get("/api/mps/3/card").json()
    assert (card["name"], card["fraction"]) == ("Rima Baškienė", "DFVL")
    figures = card["figures"]
    # Vote -1: the others split a/b, a tie, so it is not compared. Vote -2: the
    # others voted už, she voted prieš.
    assert (figures["listed"], figures["voted"]) == (2, 2)
    assert (figures["compared"], figures["same"]) == (1, 0)
    assert (figures["with_fraction"], figures["participation"]) == (0.0, 1.0)
    assert set(figures["method"]) == {"lt", "en"}
    assert [v["vote_id"] for v in card["votes"]] == [-2, -1]
    # A line spoken as the chair is procedure, not a statement.
    assert [s["excerpt"] for s in card["speeches"]] == [
        "Kalbu apie savivaldybių biudžetus."
    ]
    assert record.get("/api/mps/99/card").status_code == 404


def test_an_mp_profile_has_positions_each_fraction_and_findings(record):
    profile = record.get("/api/mps/3").json()
    assert profile["positions"] == [
        {
            "body": "Biudžeto ir finansų komitetas",
            "role": "Komiteto narė",
            "date_from": "2024-11-19",
        }
    ]
    assert [
        (f["fraction"], f["compared"], f["same"]) for f in profile["fractions"]
    ] == [("DFVL", 1, 0)]
    assert [f["title"] for f in profile["findings"]] == ["Komisijos išvada"]
    # Every MP gets the same page: one with no finding has an empty list.
    assert record.get("/api/mps/1").json()["findings"] == []


def test_the_roster_lists_current_mps_with_their_fraction(record):
    roster = {m["name"]: m["fraction"] for m in record.get("/api/mps").json()}
    assert roster == {
        "Aidas Gedvilas": None,
        "Martynas Gedvilas": None,
        "Rima Baškienė": "DFVL",
    }
