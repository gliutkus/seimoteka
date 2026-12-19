"""The party pages' live record (api/parties.py) on a small made-up party: every
rule the page states, and each total against the roll calls it opens."""

import pytest

pytest.importorskip("fastapi")

from test_agent import db  # noqa: E402, F401
from test_api import client  # noqa: E402, F401

PARTY = "Partija X"
CHOICES = ("uz", "pries", "susilaike", "a", "b", "nebalsavo")
# vote -> day, kind, stage, {MP: choice}. MPs 11, 12 and 13 were nominated by X;
# 13 took the seat on 2025-03-01, 12 left it on 2025-04-30. 21 is another party's.
VOTES = {
    -101: ("2025-01-10", "standard", "Pateikimas", {11: "uz", 12: "uz", 21: "pries"}),
    -102: ("2025-02-10", "standard", "Priėmimas", {11: "uz", 12: "nebalsavo"}),
    -103: ("2025-03-10", "standard", None, {11: "uz", 12: "susilaike", 13: "uz"}),
    -104: ("2025-04-10", "alternative", None, {11: "a", 12: "b", 13: "nebalsavo"}),
    # MP 11 was in office and is missing from the record of this vote.
    -105: ("2025-05-10", "standard", "Priėmimas", {13: "pries"}),
}


@pytest.fixture
def party(client):  # noqa: F811
    store = client.db
    for table in ("mp_fractions", "mp_positions"):
        store.execute(f"CREATE TABLE {table} (LIKE public.{table} INCLUDING ALL)")
    for table in ("mp_votes", "votes", "chunks", "documents", "mps"):
        store.execute(f"DELETE FROM {table}")
    people = [
        (11, "Ona", "Adomaitė-Balsė", PARTY, "2024-11-14", None),
        (12, "Jonas", "Balsys", PARTY, "2024-11-14", "2025-04-30"),
        (13, "Rasa", "Cibulskė", PARTY, "2025-03-01", None),
        (14, "Petras", "Trumpas", PARTY, "2024-11-14", "2024-11-14"),
        (21, "Kita", "Partija", "Partija Y", "2024-11-14", None),
        (31, "Pats", "Vienas", "Išsikėlė pats", "2024-11-14", None),
    ]
    for person in people:
        store.execute(
            "INSERT INTO mps (id, term_id, first_name, last_name, nominated_by, "
            "date_from, date_to) VALUES (%s, 10, %s, %s, %s, %s, %s)",
            person,
        )
    for vote_id, (day, kind, stage, choices) in VOTES.items():
        if stage:
            store.execute(
                "INSERT INTO agenda_items (id, sitting_id, title, stage, bill_number) "
                "VALUES (%s, 1, 'x', %s, 'XVP-7')",
                (vote_id, stage),
            )
        store.execute(
            "INSERT INTO votes (id, term_id, agenda_item_id, voted_at, question, "
            "kind, total_voted, total_for, total_against, total_abstain, "
            "total_members, source_url, page_url) VALUES (%s, 10, %s, %s, %s, %s, "
            "1, 1, 0, 0, 141, 'x', 'https://www.lrs.lt/x')",
            (
                vote_id,
                vote_id if stage else None,
                f"{day} 10:00+00",
                f"Pensijų kaupimo įstatymas {vote_id}",
                kind,
            ),
        )
        for mp_id, choice in choices.items():
            store.execute(
                "INSERT INTO mp_votes (vote_id, mp_id, choice) VALUES (%s, %s, %s)",
                (vote_id, mp_id, choice),
            )
    # A vote without individual results is in no figure.
    store.execute(
        "INSERT INTO votes (id, term_id, voted_at, question, total_voted, total_for, "
        "total_against, total_abstain, total_members, source_url, page_url) VALUES "
        "(-106, 10, '2025-05-11', 'x', 0, 0, 0, 0, 141, 'x', 'x')"
    )
    return client


def get(client, path, **params):  # noqa: F811
    response = client.get(f"/api/{path}", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def ids(client, **params):  # noqa: F811
    found = get(client, "party/votes", party=PARTY, **params)
    assert found["total"] == len(found["items"])
    return [v["vote_id"] for v in found["items"]]


def test_voting_keeps_choices_silence_and_gaps_apart(party):
    v = get(party, "party/voting", party=PARTY)
    assert (v["votes"], v["listed"], v["cast"], v["nebalsavo"]) == (5, 11, 9, 2)
    assert v["unlisted"] == 1  # MP 11 on 2025-05-10; 12 had left, 13 had not come
    # -102 and -105 have one choice each: not compared. An abstention is a choice.
    assert (v["compared"], v["unanimous"], v["split"]) == (3, 1, 2)
    assert (v["few"], v["tied"]) == (2, 1)
    kinds = {k["kind"]: k for k in v["kinds"]}
    assert [kinds["standard"][c] for c in CHOICES[:5]] == [5, 1, 1, 0, 0]
    assert [kinds["alternative"][c] for c in CHOICES[:5]] == [0, 0, 0, 1, 1]


@pytest.mark.parametrize(
    ("selection", "expected"),
    [
        ({}, [-105, -104, -103, -102, -101]),
        ({"pattern": "unanimous"}, [-101]),
        ({"pattern": "split"}, [-104, -103]),
        ({"pattern": "compared"}, [-104, -103, -101]),
        ({"pattern": "tied"}, [-104]),
        ({"pattern": "few"}, [-105, -102]),
        ({"kind": "alternative"}, [-104]),
        ({"choice": "susilaike"}, [-103]),
        ({"choice": "nebalsavo"}, [-104, -102]),
        ({"choice": "unlisted"}, [-105]),
        ({"mp": 11, "choice": "cast"}, [-104, -103, -102, -101]),
        ({"mp": 11, "choice": "unlisted"}, [-105]),
        ({"mp": 12, "choice": "nebalsavo"}, [-102]),
        ({"mp": 13}, [-105, -104, -103]),
        ({"mp": 21}, []),  # another party's MP
        ({"mp": 11, "other": 12, "pair": "both"}, [-104, -103, -101]),
        ({"mp": 11, "other": 12, "pair": "same"}, [-101]),
        ({"mp": 11, "other": 12, "pair": "different"}, [-104, -103]),
        ({"mp": 11, "other": 12, "pair": "one"}, [-102]),
        ({"since": "2025-02-10", "until": "2025-03-10"}, [-103, -102]),
        ({"stage": "Priėmimas"}, [-105, -102]),
        ({"stage": "none"}, [-104, -103]),
        ({"q": "pensiju -103"}, [-103]),  # every word, with or without marks
        ({"q": "xvp-7"}, [-105, -102, -101]),
        ({"q": "100%"}, []),
    ],
)
def test_each_total_opens_its_roll_calls(party, selection, expected):
    assert ids(party, **selection) == expected


def test_filters_apply_to_the_totals_and_the_pairs(party):
    v = get(party, "party/voting", party=PARTY, until="2025-02-28")
    assert (v["votes"], v["cast"], v["compared"]) == (2, 3, 1)
    assert {s["stage"]: s["votes"] for s in v["stages"]} == {
        "Priėmimas": 2,
        "none": 2,
        "Pateikimas": 1,
    }
    found = get(party, "party/pairs", party=PARTY, until="2025-02-28")
    pairs = {(p["mp"], p["other"]): p for p in found["pairs"]}
    assert pairs[11, 12]["both_voted"] == 1


def test_pairs_count_only_votes_both_cast(party):
    found = get(party, "party/pairs", party=PARTY)
    pairs = {
        (p["mp"], p["other"]): (p["same"], p["both_voted"], p["only_one"])
        for p in found["pairs"]
    }
    assert pairs[11, 12] == (1, 3, 1)
    assert pairs[11, 13] == (1, 1, 1)
    assert pairs[12, 13] == (0, 1, 1)
    # A pair that never met in a vote is listed, with nothing to compare.
    assert pairs[11, 14] == (0, 0, 0)
    assert len(pairs) == 6


def speak(store, document, ordinal, text, mp_id=11, name=None, section="Klausimas"):
    store.execute(
        "INSERT INTO chunks (document_id, ordinal, content, doc_type, speaker_mp_id, "
        "speaker_name, fraction, doc_date, section) VALUES (%s, %s, %s, 'stenogram', "
        "%s, %s, 'DFVL', '2025-01-10', %s)",
        (document, ordinal, text, mp_id, name, section),
    )


def test_activity_counts_turns_and_keeps_missing_apart_from_zero(party):
    store = party.db
    store.execute(
        "INSERT INTO documents (id, doc_type, title, doc_date, term_id, source_url) "
        "VALUES (7, 'stenogram', 'Posėdis', '2025-01-10', 10, 'https://e-seimas/7')"
    )
    speak(store, 7, 0, "O. ADOMAITĖ-BALSĖ (DFVL). Pradžia.")
    speak(store, 7, 1, "O. ADOMAITĖ-BALSĖ (DFVL). Tęsinys.")  # the same turn
    speak(store, 7, 2, "PIRMININKAS. Ačiū.", mp_id=12)
    speak(store, 7, 3, "O. ADOMAITĖ-BALSĖ (DFVL). Replika.")
    speak(store, 7, 4, "O. ADOMAITĖ-BALSĖ (DFVL). Kitu.", section="Kitas klausimas")
    speak(store, 7, 5, "O. BALSĖ (DFVL). Trumpiau.", mp_id=None, name="O. BALSĖ")
    for body, role, start, end in (
        ("Audito komitetas", "Komiteto narė", "2024-11-19", "2025-01-01"),
        ("Audito komitetas", "Komiteto pirmininkė", "2025-01-02", None),
        ("Teisės komitetas", "Komiteto narė", "2024-11-19", "2024-12-01"),
        ("Peticijų komisija", "Komisijos narė", "2024-12-01", None),
        ("Seimo valdyba", "Seimo Pirmininko pavaduotoja", "2024-12-01", None),
    ):
        store.execute(
            "INSERT INTO mp_positions (mp_id, body_name, role, date_from, date_to) "
            "VALUES (11, %s, %s, %s, %s)",
            (body, role, start, end),
        )
    people = {
        m["mp_id"]: m for m in get(party, "party/activity", party=PARTY)["members"]
    }
    ona, jonas, rasa, petras = (people[i] for i in (11, 12, 13, 14))
    assert (ona["speeches"], ona["speeches_unmatched"], ona["transcripts"]) == (3, 1, 1)
    assert (ona["committees"], ona["committees_now"]) == (2, 1)
    assert (ona["commissions"], ona["commissions_now"]) == (1, 1)
    assert (ona["held"], ona["listed"], ona["cast"], ona["unlisted"]) == (5, 4, 4, 1)
    # A transcript exists and they said nothing but as the chair: a true zero.
    assert (jonas["speeches"], jonas["held"], jonas["cast"]) == (0, 4, 3)
    # None of the transcripts is from this mandate: no data, not zero.
    assert (rasa["speeches"], rasa["transcripts"]) == (None, 0)
    assert (rasa["held"], rasa["days_untranscribed"]) == (3, 3)
    assert (petras["days"], petras["held"], petras["listed"]) == (1, 0, 0)

    spoken = get(party, "mps/11/speeches")
    assert spoken["total"] == 3
    assert [s["excerpt"] for s in spoken["items"]] == ["Kitu.", "Replika.", "Pradžia."]
    other = get(party, "mps/11/speeches", attributed=False)
    assert [s["excerpt"] for s in other["items"]] == ["Trumpiau."]
    assert get(party, "mps/12/speeches")["total"] == 0
    assert len(get(party, "mps/11/positions")) == 5


def test_history_shows_groups_and_mandates(party):
    store = party.db
    store.execute("INSERT INTO fractions VALUES (2, 10, 'Mišri grupė', 'MSNG')")
    for group, role, start, end in (
        (1, "Frakcijos narė", "2024-11-14", "2025-01-01"),
        (1, "Frakcijos seniūnė", "2025-01-02", "2025-02-01"),  # the same stay
        (2, "Frakcijos narė", "2025-02-01", "2025-03-01"),
        (1, "Frakcijos narė", "2025-04-01", None),  # came back
    ):
        store.execute(
            "INSERT INTO mp_fractions VALUES (11, %s, %s, %s, %s)",
            (group, role, start, end),
        )
    people = {
        m["mp_id"]: m for m in get(party, "party/history", party=PARTY)["members"]
    }
    stays = [(g["abbrev"], g["date_from"], g["date_to"]) for g in people[11]["groups"]]
    assert stays == [
        ("DFVL", "2024-11-14", "2025-02-01"),
        ("MSNG", "2025-02-01", "2025-03-01"),
        ("DFVL", "2025-04-01", None),
    ]
    assert people[12]["groups"] == []
    assert [people[i]["joined_later"] for i in (11, 12, 13, 14)] == [
        False,
        False,
        True,
        False,
    ]
    assert people[12]["date_to"] == "2025-04-30"


def test_the_coverage_names_those_the_roster_lacks(party):
    party.db.execute(
        "INSERT INTO dataset_meta (key, value) VALUES "
        "('roster_generated_at', '2026-09-23 12:11:45'), "
        "('portal_unlisted', 'Vardas Pavardė; Kita Pavardė')"
    )
    found = get(party, "party/voting", party=PARTY)["coverage"]
    assert found["roster_at"] == "2026-09-23"
    assert found["not_on_roster"] == ["Vardas Pavardė", "Kita Pavardė"]
    assert found["votes_through"] == "2025-05-10"


@pytest.mark.parametrize("path", ["voting", "votes", "pairs", "activity", "history"])
def test_no_such_party_and_self_nominated_mps(party, path):
    for name in ("Nėra tokios", "Išsikėlė pats"):
        response = party.get(f"/api/party/{path}", params={"party": name})
        assert response.status_code == 404
