"""Voice samples from sittings and the local voice profile store."""

import wave

import numpy as np
import pytest

from ingest.interviews import profiles, sittings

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
