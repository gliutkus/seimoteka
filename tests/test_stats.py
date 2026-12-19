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
