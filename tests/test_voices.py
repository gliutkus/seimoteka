"""Voice samples from sittings and the local voice profile store."""

import json
import wave

import numpy as np
import pytest

from ingest.interviews import oaths, profiles, sittings

ROOT = profiles.Path(__file__).resolve().parent.parent


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(profiles, "STORE", tmp_path / "voices")
    return tmp_path / "voices"


def test_the_default_store_is_outside_the_repository():
    assert not profiles.default_store().is_relative_to(ROOT)


def test_sitting_titles_skip_committees_and_all_day_streams():
    assert sittings.is_sitting("Seimo rytinis posėdis Nr. 65 2025-06-26", 11062)
    assert not sittings.is_sitting("Seimo Ekonomikos komiteto posėdis 2025-06-26", 3600)
    assert not sittings.is_sitting("Seimo posėdis 2025-06-26", 12 * 3600)
    assert not sittings.is_sitting("Seimo posėdis be datos", 3600)


def test_a_stenogram_gets_the_video_of_its_day_and_part_of_day():
    listing = {
        "m": {"title": "Seimo rytinis posėdis 2025-06-26", "duration": 9000},
        "e": {"title": "Seimo vakarinis posėdis 2025-06-26", "duration": 9000},
        "c": {"title": "Seimo komiteto posėdis 2025-06-26", "duration": 9000},
        "x": {"title": "Seimo posėdis 2025-06-27", "duration": 9000},
        "y": {"title": "Seimo posėdis (2) 2025-06-27", "duration": 9000},
    }
    docs = [
        (1, "2025-06-26 rytinis posėdis"),
        (2, "2025-06-26 vakarinis posėdis"),
        (3, "2025-06-27 posėdis"),  # two candidates: no match
    ]
    assert sittings.match_videos(listing, docs) == {1: "m", 2: "e"}


def test_sittings_are_chosen_by_coverage_alone():
    minutes = {
        10: {1: 5, 2: 5, 3: 5},
        11: {1: 5},
        12: {4: 5, 5: 5},
        13: {1: 0.5, 2: 0.5, 3: 0.5, 4: 0.5},  # too little speech to count
    }
    videos = {10: "a", 11: "b", 12: "c", 13: "d"}
    chosen = sittings.greedy(minutes, videos, set(), 10)
    assert [doc for doc, _ in chosen] == [10, 12, 11]


def test_every_mp_short_of_speech_gets_sittings_with_short_turns_counted():
    minutes = {
        10: {1: 9, 2: 9},  # MPs 1 and 2 already have plenty
        11: {1: 5, 3: 0.5},
        12: {3: 0.5, 4: 0.5},  # short turns of two MPs who seldom speak
        13: {3: 1.0},
        14: {2: 3},  # brings nobody short of the goal
    }
    videos = {d: str(d) for d in minutes}
    chosen = sittings.greedy_every(minutes, videos, {10}, 10)
    # 12 and 13 both bring a minute (the lower id wins the tie); 13 then brings
    # MP 3 to 1.5 and 11 to the goal of 2.0; 14 brings nobody short of it.
    assert [doc for doc, _ in chosen] == [12, 13, 11]
    assert sittings.greedy_every(minutes, videos, set(minutes), 10) == []


OATH_MEMBERS = {
    1: "Virgilijus Alekna",
    2: "Rimantas Sinkevičius",
    3: "Virginijus Sinkevičius",
    4: "Algirdas Sysas",
    5: "Robert Puchovič",
}


def oath_turn(mp_id, text="Priesaika"):
    return {"name": OATH_MEMBERS.get(mp_id, "G. Goda"), "mp_id": mp_id,
            "tokens": sittings.tokens(text)}  # fmt: skip


def chair(text):
    return oath_turn(None, text)


def heard(*phrases):
    """Timed words, one a second, each phrase starting where it is given."""
    words = []
    for start, text in phrases:
        for k, w in enumerate(sittings.tokens(text)):
            words.append({"w": w, "start": start + k, "end": start + k + 0.8})
    return words


def oath(name):
    return f"Aš, {name}, prisiekiu būti ištikimas Lietuvai. Tepadeda man Dievas!"


def test_an_oath_names_its_mp_only_when_the_spoken_name_and_stenogram_agree():
    turns = [
        chair("Kviečiu prisiekti išrinktąjį Seimo narį Virgilijų Alekną."),
        oath_turn(1, oath("Virgilijus Alekna")),
        chair("Skelbiu, kad prisiekė. Kviečiu prisiekti Rimantą Sinkevičių."),
        oath_turn(2),
        chair("Kviečiu prisiekti Algirdą Sysą."),
        oath_turn(4),
        chair("Kviečiu prisiekti Robertą Puchovičių."),
        oath_turn(5),
        chair("Robert Puchovič kalba toliau"),  # not called: not an oath
        oath_turn(5, "Dėkoju"),
    ]
    assert oaths.sworn(turns) == [1, 2, 4, 5]
    words = heard(
        (0, oath("Virgilijus Alekna")),
        (100, oath("Rimantas Sinkevičius")),
        (200, "aš manau kad prisiekiu"),  # no "Dievas" after it: not an oath
        (300, oath("Algirdas Sysas")),
        (400, oath("Algirdas Sysas")),  # heard twice: dropped
        (500, oath("Kažkas Kitas")),  # nobody on the roster
        (600, oath("Robertas Puchovičius")),  # Whisper's Lithuanian form
    )
    spans = oaths.oath_spans(turns, words, OATH_MEMBERS)
    assert [(s["mp_id"], s["said"]) for s in spans] == [
        (1, "virgilijus alekna"),
        (2, "rimantas sinkevičius"),
        (5, "robertas puchovičius"),
    ]
    first = spans[0]
    assert (first["start"], first["end"]) == (
        1.0,
        9.8 - 1.0,
    )  # "aš" to "Dievas", 1 s off each end


def test_oaths_out_of_the_stenograms_order_are_dropped():
    turns = []
    for mp in (1, 4, 5):
        turns += [chair("Kviečiu prisiekti"), oath_turn(mp)]
    words = heard(
        (0, oath("Virgilijus Alekna")),
        (100, oath("Robert Puchovič")),
        (200, oath("Algirdas Sysas")),  # sworn before Puchovič in the stenogram
    )
    kept = [s["mp_id"] for s in oaths.oath_spans(turns, words, OATH_MEMBERS)]
    assert len(kept) == 2 and kept[0] == 1


def test_a_name_too_close_to_two_mps_names_nobody():
    assert oaths.who("Sinkevičius", OATH_MEMBERS) is None
    assert oaths.who("Rimantas Sinkevičius", OATH_MEMBERS) == 2
    assert oaths.who("Virginijus Sinkevičius", OATH_MEMBERS) == 3


def test_the_ceremony_stream_is_found_and_the_interpreted_one_left_out(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(sittings, "ROOT", tmp_path)
    sittings.write(tmp_path / "channel.json", {
        "a": {"title": "2024-11-14 Seimo posėdis Nr. 1 • Seimo narių priesaikų "
                       "ceremonija", "duration": 37155},
        "b": {"title": "2024-11-14 Seimo posėdis Nr. 1 • Seimo narių priesaikos "
                       "ceremonija (anglų kalba)", "duration": 37153},
        "c": {"title": "2024-11-19 Seimo rytinis posėdis Nr. 2", "duration": 9000},
    })  # fmt: skip

    docs = [
        (237, "Seimo posėdžio stenograma, 2024-11-14, Posėdis"),
        (238, "Seimo posėdžio stenograma, 2024-11-19, Rytinis posėdis"),
    ]

    class Conn:
        def execute(self, sql):
            return type("Rows", (), {"fetchall": lambda self: docs})()

    assert oaths.ceremonies(Conn()) == [(237, "a")]


def test_turns_are_timed_by_words_found_once_in_both_texts():
    said = "labas rytas gerbiami kolegos pradedame posėdį šiandien svarstysime biudžetą"
    reply = "ačiū pirmininke aš norėčiau paklausti apie mokesčius ir pensijas dabar"
    turns = [
        {"name": "A. A", "mp_id": 1, "tokens": said.split()},
        {"name": "B. B", "mp_id": 2, "tokens": reply.split()},
    ]
    words = [
        {"w": w, "start": i * 1.0, "end": i * 1.0 + 0.8}
        for i, w in enumerate(["triukšmas", *said.split(), *reply.split()])
    ]
    spans = sittings.align(turns, words)
    assert [(s["mp_id"], s["start"], round(s["end"], 1)) for s in spans] == [
        (1, 2.0, 8.8),
        (2, 11.0, 18.8),
    ]


def test_pieces_are_spread_over_every_turn_up_to_the_limit():
    parts = profiles.pieces([(0, 25), (100, 102), (200, 260)], 40)
    assert len(parts) == 4
    assert parts[0] == (0, 10) and parts[-1][0] == 250
    assert all(e - s >= profiles.MIN_PIECE for s, e in parts)


def test_a_wav_is_read_piece_by_piece(tmp_path):
    path = tmp_path / "a.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(profiles.SAMPLE_RATE)
        w.writeframes(np.arange(3 * profiles.SAMPLE_RATE, dtype=np.int16).tobytes())
    wav = profiles.Wav(path)
    assert wav.seconds() == 3
    assert len(wav[1.0, 2.5]) == 1.5 * profiles.SAMPLE_RATE


def test_samples_round_trip_and_build_profiles(store):
    a, b = np.eye(4)[0], np.eye(4)[1]
    profiles.save_samples(
        "sittings",
        "s1",
        [
            {"mp_id": 1, "name": "A", "seconds": 100},
            {"mp_id": 2, "name": "B", "seconds": 50},
        ],
        {"titanet": np.array([a, b])},
    )
    profiles.save_samples(
        "sittings", "s2", [{"mp_id": 1, "name": "A", "seconds": 20}],
        {"titanet": np.array([a])},
    )  # fmt: skip
    assert (store.stat().st_mode & 0o777) == 0o700
    assert profiles.has_samples("sittings", "s1")
    assert profiles.samples("sittings", "campplus_zh_en") == []
    items = profiles.samples("sittings", "titanet")
    assert [(i["source"], i["mp_id"]) for i in items] == [
        ("s1", 1),
        ("s1", 2),
        ("s2", 1),
    ]
    mean, table = profiles.profiles(items)
    assert set(table) == {1, 2}
    assert table[1] @ profiles.unit(a - mean) > table[2] @ profiles.unit(a - mean)
    cover = profiles.coverage("titanet")
    assert cover[1] == {"name": "A", "seconds": 120, "sittings": 2}


def test_a_backup_is_encrypted_and_restores(store, tmp_path):
    pytest.importorskip("cryptography")
    profiles.save_samples(
        "interviews", "v1", [{"voice": "0", "mp_id": 7, "name": "Z", "seconds": 30}],
        {"titanet": np.array([np.eye(3)[2]])},
    )  # fmt: skip
    path = profiles.backup(tmp_path / "out", "correct horse")
    raw = path.read_bytes()
    assert raw.startswith(profiles.MAGIC) and b"items.json" not in raw
    with pytest.raises(SystemExit):
        profiles.restore(path, "correct horse")  # samples are already there
    with pytest.raises(Exception):  # noqa: B017 - the cipher's own error
        profiles.restore(path, "wrong", force=True)
    (store / "samples" / "interviews" / "v1" / "items.json").unlink()
    profiles.restore(path, "correct horse", force=True)
    assert profiles.samples("interviews", "titanet")[0]["mp_id"] == 7


# ------------------------------------------------------------- shadow mode

VIDEO = "2u6em3f1PoE"
MEMBERS = {"Aidas Gedvilas": 47855, "Remigijus Žemaitaitis": 65703}
PEOPLE = [
    {"name": "Remigijus Žemaitaitis", "mp_id": 65703},
    {"name": "Rūta Janutienė", "mp_id": None},
]


@pytest.fixture
def jobs(tmp_path, monkeypatch, store):
    from ingest import interviews

    monkeypatch.setattr(interviews.jobs, "JOBS", tmp_path / "interviews")
    return tmp_path / "interviews"


class FakeMatcher:
    """Voice 0 is clearly Žemaitaitis, voice 1 resembles Gedvilas a little; then
    each passage of 5 s or more on its own."""

    def scores(self, vectors):
        rows = {
            0: [(0.72, 65703), (0.41, 47855)],
            1: [(0.52, 47855), (0.4, 65703)],
            2: [(0.58, 65703), (0.3, 47855)],  # the passage of voice 0
            3: [(0.49, 47855), (0.45, 65703)],  # the passage of voice 1
        }
        return [rows[int(v[0])] for v in vectors["titanet"]]


def reviewing(jobs, monkeypatch):
    from ingest import interviews
    from ingest.interviews import shadow

    def embed(wav, groups, models=profiles.CHOSEN):
        return {"titanet": np.array([[float(i)] for i in range(len(groups))])}

    monkeypatch.setattr(profiles, "embed_groups", embed)
    monkeypatch.setattr(profiles, "Wav", lambda path: None)
    job = interviews.start(f"https://youtu.be/{VIDEO}", PEOPLE, launch_worker=False)
    utterances = [
        {"voice": 0, "start": 0.0, "end": 40.0},
        {"voice": 1, "start": 40.0, "end": 70.0},
        {"voice": 2, "start": 70.0, "end": 75.0},  # too short to match
    ]
    voices = [
        {"voice": v, "label": "ABC"[v], "seconds": s, "share": 0.3, "first": 0.0,
         "samples": []}
        for v, s in ((0, 40), (1, 30), (2, 5))
    ]  # fmt: skip
    job = interviews.update(job, state="review", voices=voices, title="Pokalbis")
    return shadow.match(job, utterances, None, matcher=FakeMatcher())


def test_the_matcher_answers_first_and_keeps_voices_local(jobs, monkeypatch):
    from ingest.interviews import shadow

    job = reviewing(jobs, monkeypatch)
    record = job["shadow"]
    assert record["round"] == 0 and record["matcher"] == "campplus_zh_en+titanet"
    assert record["voices"]["0"] == {"top": [[65703, 0.72], [47855, 0.41]],
                                     "pick": 65703}  # fmt: skip
    assert record["voices"]["1"]["pick"] is None  # 0.52 is below the threshold
    assert record["voices"]["2"] == {"top": [], "pick": None, "short": True}
    assert "vector" not in json.dumps(job)
    assert profiles.has_samples("unreviewed", VIDEO)
    assert shadow.disagreements(job, {"0": 0, "1": None, "2": None}) == []
    assert shadow.disagreements(job, {"0": 1, "1": None, "2": None}) == ["0"]
    job = shadow.first_answer(job, {"0": 1, "1": 0, "2": None})
    job = shadow.first_answer(job, {"0": 0, "1": 0, "2": None})  # the first one stays
    assert job["shadow"]["first_answer"] == {"0": None, "1": 65703, "2": None}


def test_each_confirmed_voice_is_a_test_of_the_matcher(jobs, monkeypatch):
    from ingest import interviews
    from ingest.interviews import shadow

    job = reviewing(jobs, monkeypatch)
    job = interviews.assign(job, {"0": 0, "1": 0, "2": 1})
    assert shadow.outcome(job) == {"0": "right", "1": "miss"}  # voice 2 is too short
    job = interviews.assign(job, {"0": 1, "1": None, "2": None})
    assert shadow.outcome(job) == {"0": "wrong", "1": "quiet"}


def kb_app(root):
    import sys

    if root not in sys.path:
        sys.path.insert(0, root)
    import kb_page

    kb_page.render(lambda: None)


def test_the_page_asks_for_another_listen_only_after_the_reviewer_chose(
    jobs, monkeypatch
):
    from streamlit.testing.v1 import AppTest

    from ingest import interviews, update, youtube

    monkeypatch.syspath_prepend(str(ROOT))
    import kb_page

    launched = []

    def launch(vid, command, *extra):
        launched.append(command)

    monkeypatch.setattr(interviews.jobs, "launch", launch)
    monkeypatch.setattr(interviews.jobs, "roster", lambda conn: MEMBERS)
    monkeypatch.setattr(kb_page, "key_has_limit", lambda: True)
    monkeypatch.setattr(youtube, "ROOT", jobs.parent)
    kb_page.cached_archive.clear()
    monkeypatch.setattr(kb_page.youtube_new, "JOB", jobs / "new_videos.json")
    monkeypatch.setattr(update, "JOB", jobs / "seimas_update.json")
    monkeypatch.setattr(update, "missing_vectors", lambda conn: 0)
    monkeypatch.setattr(update, "record", lambda conn: (
        dict.fromkeys(("votes", "with_results", "choices", "last_vote_at",
                       "loaded_at"), None) | {"votes": 0, "choices": 0}))  # fmt: skip
    reviewing(jobs, monkeypatch)

    app = AppTest.from_function(kb_app, args=(str(ROOT),), default_timeout=30).run()
    assert not app.exception
    page = " ".join(c.value for c in app.caption)
    assert "Balsų palyginimas" not in page  # nothing shown before the answer

    app.selectbox[0].set_value(2)  # voice A: Rūta Janutienė, not the matcher's MP
    app.checkbox[0].check()
    next(b for b in app.button if b.label == "Įkelti į žinių bazę").click().run()
    job = interviews.read_job(VIDEO)
    assert job["state"] == "review" and launched == []
    assert job["shadow"]["first_answer"]["0"] is None
    assert any("dar kartą" in w.value for w in app.warning)
    page = " ".join(c.value for c in app.caption)
    assert "siūlo **Remigijus Žemaitaitis**" in page
    assert "per mažai kalbos" in page

    app.checkbox[0].check()
    next(b for b in app.button if b.label == "Įkelti į žinių bazę").click().run()
    job = interviews.read_job(VIDEO)
    assert job["state"] == "loading" and launched == ["load"]
    assert job["assignment"]["0"] == 1  # the reviewer decides


def test_confirmed_voices_become_samples_and_go_back_when_taken_out(store):
    vectors = {"titanet": np.eye(3)}
    items = [{"voice": v, "seconds": 30} for v in ("0", "1", "2")]
    profiles.save_samples("unreviewed", VIDEO, items, vectors)
    people = {"0": PEOPLE[0], "1": None, "2": PEOPLE[1]}
    assert profiles.confirm(VIDEO, people) == 2
    assert not profiles.has_samples("unreviewed", VIDEO)
    kept = profiles.samples("interviews", "titanet")
    assert [(s["voice"], s["mp_id"], s["name"]) for s in kept] == [
        ("0", 65703, "Remigijus Žemaitaitis"),
        ("2", None, "Rūta Janutienė"),
    ]
    assert np.array_equal(kept[1]["vector"], np.eye(3)[2])
    profiles.unconfirm(VIDEO)
    assert not profiles.has_samples("interviews", VIDEO)
    again = profiles.read_source("unreviewed", VIDEO)[0]
    assert again == [{"voice": "0", "seconds": 30}, {"voice": "2", "seconds": 30}]


def test_a_voice_is_never_matched_against_its_own_video(store):
    a, b = np.eye(4)[0], np.eye(4)[1]
    vectors = {m: np.array([a, b]) for m in profiles.CHOSEN}
    two = [
        {"mp_id": 1, "name": "A", "seconds": 60},
        {"mp_id": 2, "name": "B", "seconds": 60},
    ]
    profiles.save_samples("sittings", "s1", two, vectors)
    mine = {m: np.array([a * 5]) for m in profiles.CHOSEN}
    profiles.save_samples("interviews", "v1", [{"voice": "0", "seconds": 30,
                          "mp_id": 1, "name": "A"}], mine)  # fmt: skip
    with_own = profiles.Matcher()
    without = profiles.Matcher(exclude="v1")
    assert np.allclose(with_own.means["titanet"], a * 5)
    assert without.means["titanet"] == 0
    assert without.scores({m: np.array([a]) for m in profiles.CHOSEN})[0][0][1] == 1


def test_loading_keeps_the_assigned_voices_as_samples(store):
    from ingest.interviews import store as interview_store

    items = [{"voice": v, "seconds": 30} for v in ("0", "1")]
    profiles.save_samples("unreviewed", VIDEO, items, {"titanet": np.eye(2)})
    job = {"video_id": VIDEO, "participants": PEOPLE,
           "assignment": {"0": None, "1": 0}}  # fmt: skip
    interview_store.keep_voice_samples(job)
    kept = profiles.samples("interviews", "titanet")
    assert [(s["voice"], s["mp_id"]) for s in kept] == [("1", 65703)]


def test_the_tally_counts_blind_tests_and_a_wrong_name_resets_the_run(tmp_path):
    from ingest.interviews import shadow

    def job(vid, at, pick, assigned, blind=True, state="loaded"):
        return {"video_id": vid, "state": state, "reviewed_at": at,
                "participants": PEOPLE, "assignment": {"0": assigned},
                "shadow": {"round": 0, "blind": blind,
                           "voices": {"0": {"top": [], "pick": pick}}}}  # fmt: skip

    jobs_ = [
        job("a", "2026-12-01", 65703, 0),  # right
        job("b", "2026-12-02", 65703, 1),  # wrong: Janutienė speaks
        job("c", "2026-12-03", None, 0),  # miss
        job("d", "2026-12-04", 65703, 0),  # right
        job("e", "2026-12-05", 65703, 0, blind=False),  # not counted
        job("f", "2026-12-06", 65703, 0, state="review"),  # not reviewed yet
    ]
    t = shadow.tally(jobs_)
    assert (t["tests"], t["run"], t["right"], t["wrong"], t["miss"]) == (4, 2, 2, 1, 1)
    assert t["not_blind"] == 1
    text = shadow.report(jobs_, tmp_path / "voices.md")
    assert "| tests in a row with no wrong name | 2 of 300 |" in text
    assert "- `b` voice 0" in text and "Žemaitaitis" not in text


def test_each_passage_keeps_the_name_only_when_it_matches_on_its_own(jobs, monkeypatch):
    from ingest import interviews
    from ingest.interviews import shadow

    job = reviewing(jobs, monkeypatch)
    assert job["shadow"]["passages"] == [
        {"i": 0, "voice": "0", "top": [65703, 0.58], "seconds": 40.0},
        {"i": 1, "voice": "1", "top": [47855, 0.49], "seconds": 30.0},
    ]
    utterances = [{"voice": 0, "start": 0.0, "end": 40.0},
                  {"voice": 1, "start": 40.0, "end": 70.0},
                  {"voice": 2, "start": 70.0, "end": 75.0}]  # fmt: skip
    job = interviews.assign(job, {"0": 0, "1": 0, "2": 0})
    result = [(p["i"], p["result"], p["short"])
              for p in shadow.passage_outcome(job, utterances)]  # fmt: skip
    assert result == [(0, "kept", False), (1, "unknown", False), (2, "unknown", True)]
    job = interviews.update(job, state="loaded", reviewed_at="2026-12-01")
    t = shadow.tally([job], lambda vid: utterances)
    assert t["passages"] == {"kept": 1, "unknown": 2, "short": 1,
                             "kept_seconds": 40, "seconds": 75}  # fmt: skip


# ------------------------------------------------------------------- hosts


def voice_row(video, voice, vec, channel="OpTV", mp_id=None, name=None):
    v = np.asarray(vec, dtype=float)
    return {"video_id": video, "voice": voice, "seconds": 60, "channel": channel,
            "mp_id": mp_id, "name": name,
            "vectors": {m: v for m in profiles.CHOSEN}}  # fmt: skip


def test_a_voice_recurring_in_three_episodes_of_a_channel_is_a_candidate(store):
    from ingest.interviews import hosts

    host = [1.0, 0.1, 0.0, 0.0]
    rows = [
        voice_row("v1", "0", host), voice_row("v2", "1", [1.0, 0.0, 0.1, 0.0]),
        voice_row("v3", "0", [1.0, 0.0, 0.0, 0.1], name="Rūta Janutienė"),
        voice_row("v4", "0", host, channel="Kitas"),  # another channel
        voice_row("v5", "0", host, mp_id=65703, name="Remigijus Žemaitaitis"),
        voice_row("v1", "1", [0.0, 0.0, 1.0, 0.0]),
        voice_row("v2", "0", [0.0, 0.0, -1.0, 0.0]),
    ]  # fmt: skip
    found = hosts.candidates(rows)
    assert len(found) == 1
    assert (found[0]["channel"], found[0]["episodes"]) == ("OpTV", 3)
    assert found[0]["names"] == ["Rūta Janutienė"]
    assert {(v["video_id"], v["voice"]) for v in found[0]["voices"]} == {
        ("v1", "0"), ("v2", "1"), ("v3", "0")}  # fmt: skip
    assert hosts.candidates(rows[:2]) == []  # two episodes are not enough


def test_a_named_recurring_voice_becomes_a_host_or_an_mp(store):
    from ingest.interviews import hosts

    for vid in ("aaaaaaaaaaa", "bbbbbbbbbbb"):
        profiles.save_samples(
            "interviews", vid,
            [{"voice": "0", "seconds": 60, "mp_id": None, "name": None}],
            {m: np.array([np.eye(3)[0]]) for m in profiles.CHOSEN},
        )  # fmt: skip
    pair = [{"video_id": v, "voice": "0"} for v in ("aaaaaaaaaaa", "bbbbbbbbbbb")]
    cand = {"channel": "OpTV", "voices": pair}
    with pytest.raises(ValueError):
        hosts.confirm(cand, "  ", MEMBERS)
    assert hosts.confirm(cand, "Rūta  Janutienė", MEMBERS) == "host"
    kept = profiles.samples("hosts", "titanet")
    assert [s["video_id"] for s in kept] == ["aaaaaaaaaaa", "bbbbbbbbbbb"]
    assert {s["name"] for s in kept} == {"Rūta Janutienė"}
    assert hosts.candidates() == []  # a confirmed host is not offered again
    assert hosts.confirm(cand, "Remigijus Žemaitaitis", MEMBERS) == "mp"
    named = profiles.samples("interviews", "titanet")
    assert {s["mp_id"] for s in named} == {65703}


def test_a_confirmed_hosts_voice_names_no_mp(jobs, monkeypatch):
    class HostMatcher(FakeMatcher):
        def host(self, vectors):
            return [(0.8, "Vedėja"), (0.3, "Vedėja")]

    from ingest.interviews import shadow

    job = reviewing(jobs, monkeypatch)
    job = shadow.match(job, [{"voice": 0, "start": 0.0, "end": 40.0},
                             {"voice": 1, "start": 40.0, "end": 70.0}],
                       None, matcher=HostMatcher())  # fmt: skip
    first = job["shadow"]["voices"]["0"]
    assert first["pick"] is None and first["host"] == ["Vedėja", 0.8]
    assert "host" not in job["shadow"]["voices"]["1"]


def test_the_matcher_finds_the_nearest_host(store):
    a, b, h = np.eye(4)[0], np.eye(4)[1], np.eye(4)[2]
    two = [
        {"mp_id": 1, "name": "A", "seconds": 60},
        {"mp_id": 2, "name": "B", "seconds": 60},
    ]
    profiles.save_samples("sittings", "s1", two,
                          {m: np.array([a, b]) for m in profiles.CHOSEN})  # fmt: skip
    host = [{"voice": "0", "video_id": "ccccccccccc", "seconds": 60,
             "name": "Vedėja", "channel": "OpTV"}]  # fmt: skip
    profiles.save_samples("hosts", "optv-vedeja", host,
                          {m: np.array([h]) for m in profiles.CHOSEN})  # fmt: skip
    matcher = profiles.Matcher()
    near_host = {m: np.array([0.3 * a + h]) for m in profiles.CHOSEN}
    assert matcher.scores(near_host)[0][0][1] == 1
    score, name = matcher.host(near_host)[0]
    assert name == "Vedėja" and score > matcher.scores(near_host)[0][0][0]


def test_elimination_names_the_one_guest_beside_a_host(jobs, monkeypatch):
    from ingest import interviews
    from ingest.interviews import shadow

    def record(top):
        return {"top": top, "pick": None}

    guest = [{"name": "Remigijus Žemaitaitis", "mp_id": 65703}]
    host = {"top": [[47855, 0.3]], "pick": None, "host": ["Vedėja", 0.8]}
    voices = {"0": host, "1": record([[65703, 0.55], [47855, 0.4]])}
    shadow.elimination({"participants": guest}, voices)
    assert voices["1"]["by_elimination"] == 65703 and voices["1"]["pick"] is None

    below = {"0": host, "1": record([[65703, 0.45]])}
    shadow.elimination({"participants": guest}, below)
    assert "by_elimination" not in below["1"]
    other_first = {"0": host, "1": record([[47855, 0.56], [65703, 0.55]])}
    shadow.elimination({"participants": guest}, other_first)
    assert "by_elimination" not in other_first["1"]
    two_left = {"0": host, "1": record([[65703, 0.55]]), "2": record([[65703, 0.5]])}
    shadow.elimination({"participants": guest}, two_left)
    assert not any("by_elimination" in r for r in two_left.values())
    no_host = {"1": record([[65703, 0.55]])}
    shadow.elimination({"participants": guest}, no_host)
    assert "by_elimination" not in no_host["1"]

    job = reviewing(jobs, monkeypatch)
    job["shadow"]["voices"] = voices
    job = interviews.update(job, shadow=job["shadow"])
    assert shadow.disagreements(job, {"0": None, "1": 1}) == ["1"]
    job = interviews.assign(job, {"0": 1, "1": 0, "2": None})
    assert shadow.elimination_outcome(job) == {"1": "right"}
    job = interviews.update(job, state="loaded", reviewed_at="2026-12-01")
    t = shadow.tally([job], lambda vid: [])
    assert t["elimination"] == {"tests": 1, "run": 1, "wrong": 0}


def test_a_voice_too_short_to_compare_is_not_a_test():
    from ingest.interviews import shadow

    job = {
        "participants": [{"name": "A", "mp_id": 1}],
        "assignment": {"0": 0, "1": None, "2": 0},
        "shadow": {
            "round": 0,
            "voices": {
                "0": {"top": [[1, 0.8]], "pick": 1},
                "1": {"top": [], "pick": None, "short": True},
                "2": {"top": [], "pick": None, "short": True},
            },
        },
    }
    assert shadow.outcome(job) == {"0": "right"}


def test_pieces_of_one_person_are_joined_and_other_people_are_not():
    from ingest.interviews import voices

    # 0 and 1 are one person, 2 another; 3 is a scrap of person 2; 4 was too short
    # to compare, so it has no vector and stays as it is.
    vectors = {
        0: (300.0, [np.array([1.0, 0.0, 0.0])] * 2),
        1: (200.0, [np.array([0.95, 0.1, 0.0])] * 2),
        2: (100.0, [np.array([0.3, 1.0, 0.0])] * 2),
        3: (8.0, [np.array([0.3, 0.9, 0.2])] * 2),
    }
    turns = [(float(v), v + 1.0, v) for v in range(5)]

    def joined(people=None):
        return [v for _, _, v in voices.join_alike(turns, vectors, people)]

    assert joined() == [0, 0, 2, 2, 4]
    # The number of people heard wins over the score, both ways.
    assert joined(1) == [0, 0, 0, 3, 4]
    assert joined(3) == [0, 1, 2, 2, 4]
    assert voices.join_alike(turns, {}) == turns


def test_recurring_suggestions_need_other_confirmed_episodes(store):
    from ingest.interviews import hosts

    vectors = {m: np.array([[1.0, 0.0], [0.0, 1.0]]) for m in profiles.CHOSEN}
    items = [{"name": "Rūta Janutienė", "mp_id": None}, {"name": "MP", "mp_id": 1}]
    profiles.save_samples(
        "unreviewed", "target", [{"voice": "0"}, {"voice": "1"}], vectors
    )
    for source in ("one", "two", "target"):
        profiles.save_samples("interviews", source, items, vectors)
    assert hosts.recurring_matches("target") == {}
    profiles.save_samples("interviews", "three", items, vectors)
    assert hosts.recurring_matches("target") == {
        "0": ("Rūta Janutienė", pytest.approx(1))
    }


# ------------------------------------------------------------ automatic naming


READY = {65703}


def confident(jobs, monkeypatch, people=PEOPLE):
    from ingest import interviews

    job = reviewing(jobs, monkeypatch)
    return interviews.update(job, participants=people)


def test_a_lower_score_names_only_an_mp_the_title_names(jobs, monkeypatch):
    from ingest.interviews import auto

    job = confident(jobs, monkeypatch)
    voice = job["shadow"]["voices"]["0"]
    others = [p for p in PEOPLE if p["mp_id"] != 65703]
    for best, second, titled, named in [
        (0.55, 0.40, True, True),
        (0.55, 0.41, True, False),  # another MP sounds nearly as close
        (0.54, 0.20, True, False),
        (0.69, 0.30, False, False),
        (0.70, 0.55, False, True),
    ]:
        voice.update(top=[[65703, best], [47855, second]], pick=None)
        people = PEOPLE if titled else others
        found = auto.decide({**job, "participants": people}, READY)
        assert bool(found) is named
    voice.update(top=[[65703, 0.9], [47855, 0.2]], host=["Host", 0.95])
    assert auto.voices_named(job["shadow"], READY, READY) == {}


def test_nobody_is_asked_again_about_an_mp_confirmed_three_times(jobs, monkeypatch):
    from ingest.interviews import auto

    job = confident(jobs, monkeypatch)
    job.update(state="loaded", assignment={"0": 0}, named_by="voice")
    checked = {**job, "auto_checked_at": "2026-12-21"}
    by_hand = {**job, "named_by": None}
    assert auto.needs_check(job, auto.confirmed_mps([job] * 5))
    assert auto.needs_check(job, auto.confirmed_mps([checked, by_hand, job]))
    assert not auto.needs_check(job, auto.confirmed_mps([checked, by_hand, checked]))
    assert not auto.needs_check(checked, set())


def test_a_voice_is_named_by_a_high_score_well_ahead_of_the_next_mp(jobs, monkeypatch):
    from ingest.interviews import auto

    job = confident(jobs, monkeypatch)
    assert auto.decide(job, READY) == {"0": 65703}
    assert auto.decide(job, set()) == {}
    voice = job["shadow"]["voices"]["0"]
    for best, second, named in [
        (0.70, 0.55, True),
        (0.70, 0.56, False),  # another MP sounds nearly as close
        (0.54, 0.20, False),
    ]:
        voice["top"] = [[65703, best], [47855, second]]
        assert bool(auto.decide(job, READY)) is named


def test_a_profile_is_compared_once_it_holds_two_minutes_from_three_sittings(
    monkeypatch,
):
    from ingest.interviews import auto

    rows = {
        1: {"seconds": 120, "sittings": 3},
        2: {"seconds": 119, "sittings": 9},
        3: {"seconds": 900, "sittings": 2},
    }
    monkeypatch.setattr(auto.profiles, "coverage", lambda model: rows)
    assert auto.ready_mps() == {1}


def test_a_person_reviews_when_another_mp_may_speak(jobs, monkeypatch):
    from ingest.interviews import auto

    missing = [*PEOPLE, {"name": "Aidas Gedvilas", "mp_id": 47855}]
    assert auto.decide(confident(jobs, monkeypatch, missing), READY) == {}
    both = READY | {47855}  # has a profile, but voice 1 resembles them most
    assert auto.decide(confident(jobs, monkeypatch, missing), both) == {}
    talked_about = [*PEOPLE, {"name": "Ignas Vėgėlė", "mp_id": 90930}]
    job = confident(jobs, monkeypatch, talked_about)
    assert auto.decide(job, READY | {90930}) == {"0": 65703}
    assert auto.decide(job, READY) == {}
    job = confident(jobs, monkeypatch)
    job["shadow"]["voices"]["1"].update(top=[[47855, 0.65]], pick=47855)
    assert auto.decide(job, READY) == {}
    job = confident(jobs, monkeypatch)
    assert auto.decide({**job, "draft_names": {"0": 1}}, READY) == {}
    assert auto.decide({**job, "auto_rejected": True}, READY) == {}


def test_a_voice_named_automatically_is_no_test_and_names_only_its_passages(
    jobs, monkeypatch
):
    from ingest import interviews
    from ingest.interviews import auto, shadow

    job = confident(jobs, monkeypatch)
    assert auto.name(job, {"Remigijus Žemaitaitis": 65703}, READY)
    assert job["named_by"] == "voice" and job["reviewed_at"] is None
    assert job["assignment"] == {"0": 0, "1": None, "2": None}
    utterances = [
        {"voice": 0, "start": 0.0, "end": 40.0},
        {"voice": 1, "start": 40.0, "end": 70.0},
        {"voice": 0, "start": 70.0, "end": 73.0},  # too short to check
    ]
    kept = auto.kept_passages(job, utterances)
    assert [u["voice"] for u in kept] == [0, 1, None]
    interviews.update(job, state="loaded")
    assert shadow.tally([job], lambda vid: utterances)["tests"] == 0
    # A person's own answer replaces it and counts as a person's.
    assert interviews.assign(job, {"0": 0})["named_by"] is None


def test_a_wrong_name_found_by_a_person_stops_automatic_naming(jobs, monkeypatch):
    from ingest import interviews
    from ingest.interviews import auto

    job = confident(jobs, monkeypatch)
    corrected = {**job, "state": "loaded", "video_id": "b", "assignment": {"0": 1}}
    unnamed = {**corrected, "assignment": {"0": None}}
    assert auto.wrong_names([unnamed], READY) == []
    assert auto.wrong_names([corrected], READY) == [("b", "0")]
    monkeypatch.setattr(interviews.jobs, "all_jobs", lambda: [corrected])
    assert not auto.name(job, {"Remigijus Žemaitaitis": 65703}, READY)
    assert job.get("named_by") is None


def test_a_name_marked_wrong_stops_naming_until_it_is_settled(jobs, monkeypatch):
    from ingest import interviews
    from ingest.interviews import auto, store

    job = confident(jobs, monkeypatch)
    utterances = [
        {"voice": 0, "start": 0.0, "end": 40.0, "text": "Laba diena"},
        {"voice": 1, "start": 40.0, "end": 70.0, "text": "Sveiki"},
    ]
    (jobs / VIDEO / "utterances.json").write_text(json.dumps(utterances), "utf-8")
    auto.name(job, {"Remigijus Žemaitaitis": 65703}, READY)
    job = interviews.update(job, state="loaded", loaded_at="2026-12-20")
    [passage] = auto.to_check(job)
    assert (passage["name"], passage["score"], passage["end"], passage["text"]) == (
        "Remigijus Žemaitaitis", 0.72, 40.0, "Laba diena")  # fmt: skip
    assert auto.mark_right(job)["auto_checked_at"]
    assert auto.wrong_names([job], READY) == []

    def remove(video_id):
        return interviews.update(
            interviews.read_job(video_id), state="review", round=1,
            named_by=None, assignment={}, auto_rejected=True,
        )  # fmt: skip

    monkeypatch.setattr(store, "remove", remove)
    job = auto.mark_wrong(job)
    assert auto.wrong_names([job], READY) == [(VIDEO, "0")]
    with pytest.raises(ValueError):
        auto.mark_right(job)
    # A review that gives the voice to the same MP after all settles it.
    again = {**job, "state": "loaded", "assignment": {"0": 0}}
    assert auto.wrong_names([again], READY) == []
    other = {**job, "state": "loaded", "assignment": {"0": 1}}
    assert auto.wrong_names([other], READY) == [(VIDEO, "0")]
