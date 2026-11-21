"""The API on the test schema, with the agent's real screens, tools and answer
checks and a scripted model in place of OpenRouter."""

import json

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402
from test_agent import VOTE_ANSWER, agent_with, call, db  # noqa: E402, F401

from api import app as api  # noqa: E402
from rag import agent as bot  # noqa: E402
from rag import memory  # noqa: E402

QUESTION = "Kaip balsavo Rima Baškienė?"


@pytest.fixture
def client(db):  # noqa: F811
    for table in ("conversations", "conversation_turns"):
        db.execute(f"CREATE TABLE {table} (LIKE public.{table} INCLUDING ALL)")

    def connection():
        yield db

    api.app.dependency_overrides[api.connection] = connection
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
    assert client.db.execute("SELECT count(*) FROM query_log").fetchone() == (0,)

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
