"""The interviews in the web app: the public pages, and the operator's review."""

import wave

import pytest

pytest.importorskip("fastapi")

from test_accounts import sign_in, site  # noqa: E402, F401
from test_agent import db  # noqa: E402, F401
from test_api import client  # noqa: E402, F401
from test_interviews import (  # noqa: E402
    JOB,
    MEMBERS,
    VIDEO,
    archive,
    jobs,  # noqa: F401
)

from api import accounts  # noqa: E402
from api import interviews as routes  # noqa: E402
from ingest import interviews, youtube, youtube_new  # noqa: E402
from ingest.interviews import store  # noqa: E402

REVIEW = "/api/admin/interviews"
ZEMAITAITIS, GEDVILAS = MEMBERS["Remigijus Žemaitaitis"], MEMBERS["Aidas Gedvilas"]
VOICES = [
    {"voice": n, "label": label, "seconds": 60, "share": 0.5, "first": 0.0,
     "samples": [{"start": 0.5, "end": 30.0, "text": "Labas vakaras"}]}
    for n, label in ((0, "A"), (1, "B"))
]  # fmt: skip
UTTERANCES = [
    {
        "voice": 0,
        "start": 3725.0,
        "end": 3730.0,
        "text": "labas vakaras visiems jums, mieli žiūrovai",
    },
    {
        "voice": 1,
        "start": 3731.0,
        "end": 3740.0,
        "text": "ačiū kad mane šiandien pakvietėte",
    },
    {
        "voice": 2,
        "start": 3741.0,
        "end": 3750.0,
        "text": "o čia kalba dar kažkas kitas",
    },
]


@pytest.fixture
def launched(site, jobs, monkeypatch):  # noqa: F811
    """The operator, signed in, over a small archive. Nothing is really run."""
    archive(jobs.parent, monkeypatch)
    started = []
    monkeypatch.setattr(interviews.jobs, "launch", lambda *args: started.append(args))
    monkeypatch.setattr(interviews.jobs, "roster", lambda conn: MEMBERS)
    monkeypatch.setattr(youtube_new, "JOB", jobs.parent / "new_videos.json")
    monkeypatch.setattr(routes, "key_is_unlimited", lambda: False)
    monkeypatch.setattr(accounts, "ADMIN_EMAILS", {"jonas@example.lt"})
    sign_in(site)
    return started


def under_review(pick=None, **fields):
    """A job waiting for names; the matcher says voice A is `pick`'s."""
    row = {"top": [[GEDVILAS, 0.7]], "pick": pick}
    job = {
        **JOB, "state": "review", "stage": "",
        "created_at": "2026-12-01T00:00:00+00:00",
        "assignment": {}, "voices": VOICES,
        "shadow": {"round": 0, "voices": {"0": row, "1": {"top": [], "pick": None}}},
        **fields,
    }  # fmt: skip
    folder = interviews.job_dir(VIDEO)
    folder.mkdir(parents=True, exist_ok=True)
    return interviews.jobs.save_job(job)


def load(conn):
    people = [*JOB["participants"]]
    job = {**JOB, "participants": people, "assignment": {"0": 1, "1": 0},
           "voices": VOICES, "duration": 3800.4}  # fmt: skip
    conn.execute("CREATE TABLE IF NOT EXISTS documents "
                 "(LIKE public.documents INCLUDING ALL)")  # fmt: skip
    conn.execute("CREATE TABLE IF NOT EXISTS chunks (LIKE public.chunks INCLUDING ALL)")
    # The fixture numbers its rows by hand, so new ones must start above them.
    for table in ("documents", "chunks"):
        conn.execute(f"CREATE SEQUENCE IF NOT EXISTS {table}_ids START 1000")
        conn.execute(f"ALTER TABLE {table} ALTER id SET DEFAULT nextval('{table}_ids')")
    store.write_document(conn, job, UTTERANCES)


# ------------------------------------------------------------------ for everyone


def test_public_catalog_lists_speakers_without_transcripts(client):  # noqa: F811
    load(client.db)
    [listed] = client.get("/api/interviews").json()
    assert listed["title"] == JOB["title"]  # without the channel the record puts first
    assert listed["duration"] == 3800
    assert [(s["name"], s["mp_id"]) for s in listed["speakers"]] == [
        ("Remigijus Žemaitaitis", ZEMAITAITIS),
        ("Rūta Janutienė", None),
    ]
    assert set(listed) == {
        "video_id",
        "title",
        "channel",
        "published",
        "duration",
        "speakers",
    }
    assert client.get(f"/api/interviews/{VIDEO}").status_code == 404


# ------------------------------------------------------------------ the operator


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", ""),
        ("GET", "/videos"),
        ("GET", "/voice-coverage"),
        ("POST", "/videos"),
        ("POST", "/prepare"),
        ("POST", "/search"),
        ("GET", "/recurring"),
        ("POST", "/recurring"),
        ("GET", f"/{VIDEO}"),
        ("GET", f"/{VIDEO}/clip?start=0&end=5"),
        ("POST", f"/{VIDEO}/people"),
        ("POST", f"/{VIDEO}/voices"),
        ("POST", f"/{VIDEO}/suggestions"),
        ("POST", f"/{VIDEO}/separate"),
        ("POST", f"/{VIDEO}/retry"),
        ("POST", f"/{VIDEO}/unload"),
        ("DELETE", f"/{VIDEO}"),
        ("PUT", f"/{VIDEO}/no-mp"),
        ("DELETE", f"/{VIDEO}/no-mp"),
    ],
)
def test_nobody_else_can_use_the_review(site, launched, method, path):  # noqa: F811
    under_review()
    site.post("/api/auth/logout")
    sign_in(site, "kitas@example.lt")
    assert site.request(method, REVIEW + path, json={}).status_code == 403
    assert interviews.read_job(VIDEO)["state"] == "review"
    assert launched == []


def test_a_server_without_the_recordings_says_so(site, launched, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(youtube, "ROOT", tmp_path / "nothing")
    assert site.get(REVIEW).json()["available"] is False
    link = {"link": JOB["url"], "people": ["Aidas Gedvilas"]}
    assert site.post(f"{REVIEW}/videos", json=link).status_code == 404
    assert launched == []


def test_the_videos_are_listed_and_prepared(site, launched):  # noqa: F811
    assert site.get(REVIEW).json()["states"] == {
        VIDEO: "todo",
        "aaaaaaaaaaa": "unusable",
    }
    assert [v["video_id"] for v in site.get(f"{REVIEW}/videos").json()][0] == VIDEO
    ids = {"video_ids": [VIDEO, "aaaaaaaaaaa"]}  # one cannot be used
    assert site.post(f"{REVIEW}/prepare", json=ids).json() == {"started": 1}
    assert launched == [(VIDEO, "run")]
    found = site.get(f"{REVIEW}/{VIDEO}").json()
    assert found["state"] == "queued"
    assert found["job"]["people"] == [
        {"name": "Remigijus Žemaitaitis", "mp_id": ZEMAITAITIS}
    ]


def test_the_likely_host_is_filled_in_beside_the_mp(site, launched, monkeypatch):  # noqa: F811
    youtube.save(
        youtube.ROOT / "descriptions" / f"{VIDEO}.json",
        {"description": "Laidą veda Rūta Janutienė."},
    )
    monkeypatch.setattr(routes, "_archive", None)
    assert site.get(f"{REVIEW}/{VIDEO}").json()["hosts"] == ["Rūta Janutienė"]
    site.post(f"{REVIEW}/prepare", json={"video_ids": [VIDEO]})
    people = interviews.read_job(VIDEO)["participants"]
    assert [(p["name"], p["mp_id"]) for p in people] == [
        ("Remigijus Žemaitaitis", ZEMAITAITIS),
        ("Rūta Janutienė", None),
    ]


def test_a_video_is_started_by_link_with_mps_and_others(site, launched):  # noqa: F811
    ask = {"link": f"https://youtu.be/{VIDEO}", "voices": 2,
           "people": ["Aidas  Gedvilas", "Rūta Janutienė"]}  # fmt: skip
    assert site.post(f"{REVIEW}/videos", json=ask).status_code == 202
    people = interviews.read_job(VIDEO)["participants"]
    assert [p["mp_id"] for p in people] == [GEDVILAS, None]
    refused = site.post(f"{REVIEW}/videos", json={**ask, "link": "https://a.lt"})
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "not a YouTube link",
    )


def test_naming_the_voices_loads_the_interview(site, launched):  # noqa: F811
    under_review()
    answer = {"voices": {"0": 1}}
    refused = site.post(f"{REVIEW}/{VIDEO}/voices", json=answer)
    assert refused.status_code == 422  # voice B has no answer
    bad = {"voices": {"0": 1, "1": 5}}
    assert site.post(f"{REVIEW}/{VIDEO}/voices", json=bad).status_code == 422
    assert launched == []
    answer = {"voices": {"0": 1, "1": None}}
    found = site.post(f"{REVIEW}/{VIDEO}/voices", json=answer).json()
    assert found["state"] == "loading"
    assert launched == [(VIDEO, "load")]
    assert interviews.read_job(VIDEO)["assignment"] == {"0": 1, "1": None}
    # A second click does not load it twice.
    assert site.post(f"{REVIEW}/{VIDEO}/voices", json=answer).status_code == 409
    assert len(launched) == 1


def test_the_matcher_is_shown_only_after_the_first_answer(site, launched):  # noqa: F811
    under_review(pick=GEDVILAS)
    page = site.get(f"{REVIEW}/{VIDEO}")
    assert all(v["match"] is None for v in page.json()["job"]["voices"])
    assert page.json()["job"]["listen_again"] is False
    answer = {"voices": {"0": 0, "1": 1}}
    found = site.post(f"{REVIEW}/{VIDEO}/voices", json=answer).json()
    assert (found["state"], found["job"]["listen_again"]) == ("review", True)
    assert found["job"]["voices"][0]["match"]["named"] == "Aidas Gedvilas"
    assert launched == []
    # The person decides: the same answer again is taken.
    site.post(f"{REVIEW}/{VIDEO}/voices", json=answer)
    assert launched == [(VIDEO, "load")]
    job = interviews.read_job(VIDEO)
    assert job["assignment"] == {"0": 0, "1": 1}
    assert job["shadow"]["first_answer"] == {"0": ZEMAITAITIS, "1": None}


def test_a_key_without_a_limit_needs_consent(site, launched, monkeypatch):  # noqa: F811
    monkeypatch.setattr(routes, "key_is_unlimited", lambda: True)
    under_review()
    answer = {"voices": {"0": 0, "1": 1}}
    assert site.get(f"{REVIEW}/{VIDEO}").json()["job"]["needs_key_consent"] is True
    assert site.post(f"{REVIEW}/{VIDEO}/voices", json=answer).status_code == 422
    site.post(f"{REVIEW}/{VIDEO}/voices", json={**answer, "allow_unlimited": True})
    assert launched == [(VIDEO, "load", "--allow-unlimited")]


def test_clips_people_splitting_and_marks(site, launched):  # noqa: F811
    under_review()
    with wave.open(str(interviews.job_dir(VIDEO) / "audio.wav"), "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(b"\0\0" * 16000 * 20)
    clip = site.get(f"{REVIEW}/{VIDEO}/clip?start=1&end=19")
    assert clip.headers["content-type"] == "audio/wav"
    assert len(clip.content) == 44 + 2 * 16000 * routes.CLIP_SECONDS

    added = site.post(f"{REVIEW}/{VIDEO}/people", json={"name": "Aidas Gedvilas"})
    assert added.json()["job"]["people"][-1]["mp_id"] == GEDVILAS
    assert site.post(f"{REVIEW}/{VIDEO}/unload").status_code == 409

    split = site.post(f"{REVIEW}/{VIDEO}/separate", json={"voices": 3}).json()
    assert (split["state"], split["job"]["round"]) == ("queued", 1)
    assert launched == [(VIDEO, "run")]
    assert site.delete(f"{REVIEW}/{VIDEO}").status_code == 422  # it is running

    under_review()
    assert site.delete(f"{REVIEW}/{VIDEO}").status_code == 204
    assert site.put(f"{REVIEW}/{VIDEO}/no-mp", json={}).status_code == 204
    assert site.get(f"{REVIEW}/{VIDEO}").json()["state"] == "no_mp"
    assert site.delete(f"{REVIEW}/{VIDEO}/no-mp").status_code == 204
    assert site.get(f"{REVIEW}/{VIDEO}").json()["state"] == "todo"


def test_a_recurring_voice_is_named_from_what_is_offered(site, launched, monkeypatch):  # noqa: F811
    voices = [{"video_id": v, "voice": "0", "seconds": 60}
              for v in (VIDEO, "aaaaaaaaaaa", "bbbbbbbbbbb")]  # fmt: skip
    offered = {"channel": "OpTV", "episodes": 3, "seconds": 180, "names": [],
               "voices": voices}  # fmt: skip
    named = []
    monkeypatch.setattr(routes.hosts, "candidates", lambda: [offered])
    monkeypatch.setattr(
        routes.hosts,
        "confirm",
        lambda found, name, members: named.append(found) or "host",
    )
    under_review()
    [shown] = site.get(f"{REVIEW}/recurring").json()
    assert (shown["voices"][0]["label"], shown["voices"][0]["start"]) == ("A", 0.5)
    chosen = [{"video_id": v["video_id"], "voice": "0"} for v in voices[:2]]
    ask = {"name": "Rūta Janutienė", "voices": chosen}
    assert site.post(f"{REVIEW}/recurring", json=ask).json() == {"kind": "host"}
    assert named[0]["voices"] == voices[:2]
    ask["voices"][0]["voice"] = "7"
    assert site.post(f"{REVIEW}/recurring", json=ask).status_code == 422


def test_the_public_list_never_shows_a_video_under_review(site, launched):  # noqa: F811
    site.db.execute("CREATE TABLE IF NOT EXISTS documents "
                    "(LIKE public.documents INCLUDING ALL)")  # fmt: skip
    under_review()
    assert site.get("/api/interviews").json() == []
    assert site.get(f"/api/interviews/{VIDEO}").status_code == 404


def test_reviewer_access_and_revocation(site, launched, monkeypatch):  # noqa: F811
    from test_accounts import post
    from test_api import ask, new_conversation

    from api import limits

    under_review()
    roles = "/api/admin/reviewers"
    email = "review@example.lt"
    grant = {"email": email, "enabled": True}
    assert site.post(roles, json=grant).status_code == 404
    admin_cookie = site.cookies[accounts.SESSION]
    sign_in(site, email)
    reviewer_cookie = site.cookies[accounts.SESSION]
    assert site.post(roles, json=grant).status_code == 403
    site.cookies.clear()
    site.cookies.set(accounts.SESSION, admin_cookie)
    assert site.post(roles, json=grant).status_code == 204
    assert site.get(roles).json() == [email]
    site.cookies.set(accounts.SESSION, reviewer_cookie)
    me = site.get("/api/me").json()
    assert me["is_reviewer"] and not me["is_admin"]
    assert site.post(f"{REVIEW}/{VIDEO}/suggestions").status_code == 403
    assert site.get(REVIEW + "/voice-coverage").status_code == 403
    monkeypatch.setattr(limits, "TURNS_PER_CONVERSATION", 1)
    monkeypatch.setattr(limits, "questions", limits.Window(1))
    conversation = new_conversation(site)
    ask(site, conversation)
    ask(site, conversation)
    assert not limits.questions.seen
    monkeypatch.setattr(limits, "DAILY_COST_USD", 1)
    monkeypatch.setattr(limits, "spent_today", lambda conn: 2)
    assert post(site, conversation).status_code == 503
    assert site.get(roles).status_code == 403
    assert site.post(roles, json=grant).status_code == 403
    assert site.get("/api/admin/stats").status_code == 403
    assert site.get(REVIEW + "/videos").status_code == 403
    assert site.post(REVIEW + "/search").status_code == 403
    path = f"{REVIEW}/{VIDEO}"
    names = {"voices": {"0": 0, "1": None}}
    assert site.post(path + "/voices", json=names).status_code == 403
    assert site.delete(path).status_code == 403
    assert site.post(path + "/names", json={"voices": {}}).status_code == 422
    assert site.post(path + "/names", json=names).status_code == 204
    assert site.get(REVIEW).json()["jobs"][0]["names_saved"]
    assert site.get(path).json()["job"]["voices"][0]["person"] == 0
    assert interviews.read_job(VIDEO)["state"] == "review"
    assert not launched
    site.cookies.set(accounts.SESSION, admin_cookie)
    assert site.get(path).json()["job"]["voices"][0]["person"] == 0
    assert site.post(roles, json={**grant, "enabled": False}).status_code == 204
    site.cookies.set(accounts.SESSION, reviewer_cookie)
    assert site.get(REVIEW).status_code == 403
    assert site.post(path + "/names", json=names).status_code == 403
    assert not site.get("/api/me").json()["is_reviewer"]


def test_voice_coverage_counts_audio_once_and_requires_both_models(
    site,  # noqa: F811
    launched,
    monkeypatch,
):
    url = REVIEW + "/voice-coverage"
    assert site.get(url).json() is None
    (routes.profiles.STORE / "samples" / "sittings").mkdir(parents=True)

    def coverage(model):
        rows = {GEDVILAS: {"seconds": 18, "sittings": 1}}
        if model == routes.profiles.CHOSEN[0]:
            rows[ZEMAITAITIS] = {"seconds": 125, "sittings": 2}
        return rows

    monkeypatch.setattr(routes.profiles, "coverage", coverage)
    under_review(assignment={"0": 0, "1": 0})
    assert all(not m["interview_seconds"] for m in site.get(url).json()["members"])
    under_review(state="loaded", assignment={"0": 0, "1": 0})
    result = site.get(url)
    assert "no-store" in result.headers["cache-control"]
    people = {m["mp_id"]: m for m in result.json()["members"]}
    assert people[GEDVILAS]["ready"] and people[GEDVILAS]["sitting_seconds"] == 18
    assert not people[ZEMAITAITIS]["ready"]
    assert people[ZEMAITAITIS]["interview_seconds"] == 120
    assert people[ZEMAITAITIS]["interviews"] == 1


def test_assisted_review_requires_confirmation_and_is_not_blind(
    site,  # noqa: F811
    launched,
    monkeypatch,
):
    under_review(pick=GEDVILAS)
    monkeypatch.setattr(
        routes.hosts, "recurring_matches", lambda _: {"1": ("Rūta Janutienė", 0.93)}
    )
    path = f"{REVIEW}/{VIDEO}"
    assert site.post(path + "/suggestions").json() == {
        "0": "Aidas Gedvilas",
        "1": "Rūta Janutienė",
    }
    job = interviews.read_job(VIDEO)
    assert not job["assignment"] and not job["shadow"]["blind"]
    assert len(job["participants"]) == 2 and not launched
    answer = {"voices": {"0": None, "1": 1}, "accepted": {"0": "Other"}}
    assert site.post(path + "/voices", json=answer).status_code == 422
    answer["accepted"]["0"] = "Aidas Gedvilas"
    assert site.post(path + "/voices", json=answer).status_code == 200
    job = interviews.read_job(VIDEO)
    assert job["participants"][2]["mp_id"] == GEDVILAS
    assert job["assignment"] == {"0": 2, "1": 1}
    assert routes.shadow.tally([{**job, "state": "loaded"}])["tests"] == 0


def test_suggestions_preserve_draft_and_manual_override(site, launched):  # noqa: F811
    path = f"{REVIEW}/{VIDEO}"
    under_review(pick=GEDVILAS, draft_names={"0": None, "1": None})
    assert site.post(path + "/suggestions").json() == {}
    assert site.get(path).json()["job"]["has_answers"]
    under_review(pick=GEDVILAS)
    site.post(path + "/suggestions")
    assert (
        site.post(path + "/voices", json={"voices": {"0": 0, "1": None}}).status_code
        == 200
    )
    assert interviews.read_job(VIDEO)["assignment"] == {"0": 0, "1": None}
    assert launched == [(VIDEO, "load")]
