"""The operator's account, and the page counts it sees."""

from uuid import uuid4

import pytest

pytest.importorskip("fastapi")

from test_accounts import count, post, sign_in, site  # noqa: E402, F401
from test_agent import db  # noqa: E402, F401
from test_api import QUESTION, ask, client, new_conversation  # noqa: E402, F401

from api import accounts, limits, stats  # noqa: E402

PERSON = {"User-Agent": "Mozilla/5.0 Firefox/150"}


@pytest.fixture
def admin(site, monkeypatch):  # noqa: F811
    monkeypatch.setattr(accounts, "ADMIN_EMAILS", {"jonas@example.lt"})
    monkeypatch.setattr(stats, "views", limits.Window(100))
    monkeypatch.setattr(stats, "seconds_by_address", limits.Window(100))
    return site


def view(site, page, **more):  # noqa: F811
    body = {"id": str(uuid4()), "page": page, **more}
    response = site.post("/api/views", json=body, headers=PERSON)
    return response.status_code, body["id"]


def test_the_operator_has_no_limits(admin, monkeypatch):
    sign_in(admin)
    assert admin.get("/api/me").json()["is_admin"] is True
    monkeypatch.setattr(limits, "questions", limits.Window(1))
    monkeypatch.setattr(limits, "conversations", limits.Window(1))
    monkeypatch.setattr(limits, "TURNS_PER_CONVERSATION", 1)
    monkeypatch.setattr(limits, "DAILY_COST_USD", 0.000001)
    new_conversation(admin)
    conversation = new_conversation(admin)
    for _ in range(4):
        ask(admin, conversation)
    # Anyone else with an account keeps them.
    admin.post("/api/auth/logout")
    sign_in(admin, "kitas@example.lt")
    assert post(admin, conversation).status_code == 429


def test_only_the_operator_sees_statistics(admin):
    assert admin.get("/api/admin/stats").status_code == 403
    sign_in(admin, "kitas@example.lt")
    assert admin.get("/api/admin/stats").status_code == 403
    assert admin.get("/api/me").json()["is_admin"] is False


def test_statistics_say_what_was_opened_from_where_and_asked(admin):
    conversation = new_conversation(admin)
    ask(admin, conversation)
    ask(admin, conversation, "Kas yra blogiausias Seimo narys?")
    _, home = view(admin, "home", source="www.google.com")
    view(admin, "home", phone=True)
    view(admin, "mp", item="3", from_page="home")
    view(admin, "out", item="www.lrs.lt", from_page="mp")
    admin.db.execute(
        "UPDATE page_views SET viewed_at = now() - interval '1 minute' "
        "WHERE page = 'home'"
    )
    url = f"/api/views/{home}/seconds"
    for seconds in (40, 12):  # a later, smaller report does not shorten it
        assert admin.post(url, json={"seconds": seconds}).status_code == 204

    sign_in(admin)
    view(admin, "about")  # the operator's own visits are not counted
    found = admin.get("/api/admin/stats", params={"days": 7}).json()
    totals = found["totals"]
    assert (totals["views"], totals["arrivals"], totals["phone_views"]) == (3, 2, 1)
    assert (totals["questions"], totals["accounts"]) == (2, 1)
    assert (totals["free_browsers"], totals["free_used_up"]) == (1, 0)
    assert len(found["days"]) == 7
    assert (found["days"][-1]["questions"]) == 2
    assert found["pages"][0] == {"page": "home", "views": 2, "seconds": 40}
    assert found["steps"] == [{"from_page": "home", "page": "mp", "count": 1}]
    assert found["sources"] == [
        {"name": "", "count": 1},
        {"name": "www.google.com", "count": 1},
    ]
    assert found["links_out"] == [{"name": "www.lrs.lt", "count": 1}]
    assert found["items"][0]["name"] == "Rima Baškienė"
    assert found["kinds"] == [
        {"name": "guard:judgement", "count": 1},
        {"name": "voting_record", "count": 1},
    ]
    assert found["questions"][1]["question"] == QUESTION
    assert found["endings"] == [
        {"name": "answered", "count": 1},
        {"name": "refused", "count": 1},
    ]
    assert found["questions"][0]["status"] == "refused"
    assert len(found["turn_ms"]) == 2
    timings = {row["step"]: row for row in found["timings"]}
    assert timings["model:answer"]["count"] == 2
    assert timings["tool:voting_record"]["failed"] == 0


def test_a_time_longer_than_has_passed_is_cut(admin):
    _, page = view(admin, "home")
    admin.post(f"/api/views/{page}/seconds", json={"seconds": 10**9})
    [(seconds,)] = admin.db.execute("SELECT seconds FROM page_views").fetchall()
    assert seconds <= 5


def test_robots_floods_and_odd_values_are_not_counted(admin, monkeypatch):
    body = {"id": str(uuid4()), "page": "home"}
    robot = {"User-Agent": "Googlebot/2.1"}
    assert admin.post("/api/views", json=body, headers=robot).status_code == 204
    assert view(admin, "elsewhere")[0] == 422
    assert view(admin, "home", source="evil.lt/path?q=1")[0] == 422
    assert count(admin, "page_views") == 0
    monkeypatch.setattr(stats, "views", limits.Window(1))
    view(admin, "home")
    view(admin, "home")
    assert count(admin, "page_views") == 1


def seen(site):  # noqa: F811
    found = site.db.execute("SELECT kind, name, n::int FROM counters ORDER BY 1, 2")
    return found.fetchall()


def happen(site, kind, name, headers=PERSON):  # noqa: F811
    body = {"kind": kind, "name": name}
    return site.post("/api/happenings", json=body, headers=headers).status_code


def test_people_turned_away_and_signing_in_are_counted(admin, monkeypatch):
    monkeypatch.setattr(accounts, "FREE_QUESTIONS", 1)
    conversation = new_conversation(admin)
    assert post(admin, conversation).status_code == 200
    for _ in range(2):
        refused = post(admin, conversation)
        assert (refused.status_code, refused.json()) == (401, {"detail": "sign_in"})
    monkeypatch.setattr(limits, "conversations", limits.Window(1))
    new_conversation(admin)
    late = admin.post("/api/conversations")
    assert late.status_code == 429 and int(late.headers["Retry-After"]) > 0
    sign_in(admin)
    assert seen(admin) == [
        ("refused", "sign_in", 2),
        ("refused", "too_many_questions", 1),
        ("signin", "code_sent", 1),
        ("signin", "email", 1),
    ]


def test_a_refusal_stands_when_it_cannot_be_counted(admin, monkeypatch):
    admin.db.execute("DROP TABLE counters")
    admin.db.execute("CREATE TABLE counters (nothing int)")
    monkeypatch.setattr(limits, "conversations", limits.Window(1))
    new_conversation(admin)
    assert admin.post("/api/conversations").status_code == 429


def test_only_known_happenings_of_people_are_counted(admin):
    assert happen(admin, "action", "source_opened") == 204
    assert happen(admin, "action", "source_opened") == 204
    assert happen(admin, "error", "browser:vote") == 204
    assert happen(admin, "action", "Jonas Jonaitis") == 422
    assert happen(admin, "refused", "sign_in") == 422
    assert happen(admin, "action", "filtered", {"User-Agent": "Googlebot"}) == 204
    counted = [("action", "source_opened", 2), ("error", "browser:vote", 1)]
    assert seen(admin) == counted
    sign_in(admin)
    happen(admin, "action", "filtered")  # the operator's own
    found = admin.get("/api/admin/stats").json()["counted"]
    assert {"kind": "action", "name": "source_opened", "count": 2} in found
    assert not [row for row in found if row["name"] == "filtered"]


def test_an_answer_is_rated_and_the_last_word_counts(admin):
    turn = ask(admin, new_conversation(admin))[0]["id"]
    url = f"/api/turns/{turn}/rating"
    assert admin.post(url, json={"useful": True}).status_code == 204
    body = {"useful": False, "reason": "incomplete"}
    assert admin.post(url, json=body).status_code == 204
    assert admin.post(url, json={**body, "reason": "free text"}).status_code == 422
    missing = f"/api/turns/{uuid4()}/rating"
    assert admin.post(missing, json={"useful": True}).status_code == 404
    sign_in(admin)
    found = admin.get("/api/admin/stats").json()
    assert (found["totals"]["useful"], found["totals"]["not_useful"]) == (0, 1)
    [down] = found["rated_down"]
    assert (down["turn_id"], down["question"]) == (turn, QUESTION)
    assert down["reason"] == "incomplete"


def test_days_outlive_the_rows_they_were_counted_from(admin):
    from api import retention

    store = admin.db
    for days in (1, 100, 100):
        store.execute(
            "INSERT INTO page_views (id, page, viewed_at) VALUES "
            "(%s, 'home', now() - make_interval(days => %s))",
            (uuid4(), days),
        )
    view(admin, "home", campaign="naujienlaiskis")
    retention.purge(store, 90)
    # The purge may run again when only part of a day is left.
    store.execute(
        "INSERT INTO page_views (id, page, viewed_at) VALUES "
        "(%s, 'home', now() - interval '100 days')",
        (uuid4(),),
    )
    retention.purge(store, 90)
    assert count(admin, "page_views") == 2
    sign_in(admin)

    def views(days):
        found = admin.get("/api/admin/stats", params={"days": days}).json()
        return found["totals"]["views"], found["before"]["views"]

    assert views(365) == (4, 0)
    assert views(90) == (2, 2)
    assert views(1) == (1, 1)
    found = admin.get("/api/admin/stats", params={"days": 7}).json()
    assert found["campaigns"] == [{"name": "naujienlaiskis", "count": 1}]
    assert sum(hour["views"] for hour in found["hours"]) == 2


def test_searches_models_and_documents_are_summed(admin):
    store = admin.db
    [(chunk, document)] = store.execute(
        "SELECT id, document_id FROM chunks ORDER BY id LIMIT 1"
    ).fetchall()
    steps = (
        '[{"step": "model:answer", "ms": 5, "model": "a", "error": "down"},'
        ' {"step": "model:answer", "ms": 9, "model": "FALLBACK", "input_tokens": 10,'
        ' "output_tokens": 2, "cost_usd": 0.5}]'
    ).replace("FALLBACK", stats.CHAT_FALLBACK_MODEL)
    for chunks, mode in (([chunk, chunk], "hybrid"), ([chunk], "bm25"), ([], None)):
        store.execute(
            "INSERT INTO query_log (question, retrieval_mode, chunk_ids, tools_called, "
            "latency_ms, steps) VALUES ('q', %s, %s, '{search_documents}', 900, %s)",
            (mode, chunks, steps),
        )
    sign_in(admin)
    found = admin.get("/api/admin/stats").json()
    assert found["searches"] == {"questions": 3, "nothing_found": 1, "words_only": 1}
    assert [row["count"] for row in found["documents"]] == [2]
    main, fallback = sorted(found["models"], key=lambda row: row["fallback"])
    assert (main["calls"], main["failed"], main["fallback"]) == (3, 3, False)
    assert (fallback["input_tokens"], fallback["cost_usd"]) == (30, 1.5)
    assert found["days"][-1]["median_ms"] == 900
