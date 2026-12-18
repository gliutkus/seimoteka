"""Votes from the open data portal: who is who, what stops a load, and who is said
not to have voted."""

from collections import Counter
from datetime import date, datetime, timedelta

from ingest import portal, seimas
from ingest.portal import Ballot

START = datetime(2026, 9, 1, 10, tzinfo=seimas.VILNIUS)


def ballot(n, choices, *, verdict="pritarta", alternative=None):
    tally = Counter(choices.values())
    return Ballot(
        id=-n,
        voted_at=START + timedelta(days=n),
        question="Klausimas (Nr. XVP-1)",
        formulation="dėl priėmimo",
        alternative=alternative,
        verdict=verdict,
        tally=(
            tally["uz"] + tally["a"],
            tally["pries"] + tally["b"],
            tally["susilaike"],
        ),
        agenda_item_id=None,
        source_url="x",
        choices=choices,
    )


def read_from_lrs(b, choices, **changes):
    return {
        "time": b.voted_at,
        "tally": b.tally,
        "individual": True,
        "page_read": True,
        "kind": b.kind,
        "result": b.result,
        "choices": choices,
        **changes,
    }


def test_a_shorter_name_is_matched_by_its_votes_and_a_newcomer_is_not(monkeypatch):
    monkeypatch.setattr(portal, "SAME_PERSON", 3)
    roster = {1: "Ona Onaitė", 2: "Rūta Rūtaitė-Jonienė", 3: "Jonas Jonaitis"}
    names = {"o": "ONA ONAITĖ", "r": "RŪTA RŪTAITĖ", "n": "NAUJAS NARYS"}
    ballots, votes = {}, {}
    for n, (ruta, jonas) in enumerate(
        [("uz", "uz"), ("pries", "uz"), ("susilaike", "pries")], 1
    ):
        ballots[-n] = ballot(n, {"o": "uz", "r": ruta})
        votes[-n] = read_from_lrs(ballots[-n], {1: "uz", 2: ruta, 3: jonas})
    ballots[-9] = ballot(9, {"n": "uz", "o": "uz"})
    assert portal.people(ballots, names, votes, roster) == {"o": 1, "r": 2}


def test_any_disagreement_with_the_record_is_counted():
    b = ballot(1, {"o": "uz", "r": "pries"})
    who = {"o": 1, "r": 2}
    right = {1: "uz", 2: "pries"}

    def wrong(**changes):
        return portal.compare(
            {-1: b}, who, {-1: read_from_lrs(b, changes.pop("cast", right), **changes)}
        )[1]

    assert not wrong()
    assert wrong(cast={1: "uz", 2: "susilaike"}) == {"choice differs": 1}
    assert wrong(cast={**right, 3: "uz"}) == {"choice differs": 1}
    assert wrong(tally=(2, 0, 0)) == {"tally differs": 1}
    assert wrong(result="sprendimas nepriimtas") == {"result differs": 1}
    assert wrong(time=START) == {"time differs": 1}
    counts, _ = portal.compare({}, who, {-1: read_from_lrs(b, right)})
    assert counts == {"votes the portal lacks": 1}
    odd = ballot(2, {"o": "uz"}, verdict="kita")
    assert portal.compare({-2: odd}, who, {})[1] == {"unknown verdict": 1}


def test_the_portals_verdicts_become_the_published_words():
    assert ballot(1, {}, verdict="nepritarta").result == "sprendimas nepriimtas"
    assert ballot(1, {}, verdict="P").result == "nepritarta"
    assert ballot(1, {}, verdict="P", alternative="B").result == (
        "pritarta formuluotei B"
    )
    assert ballot(1, {}, verdict=None).result is None


def test_a_member_is_said_not_to_vote_only_while_known_to_hold_the_seat():
    ballots = {
        -1: ballot(1, {"o": "uz", "r": "uz"}),
        -2: ballot(2, {"o": "uz", "new": "uz"}),
        -3: ballot(3, {"r": "uz"}),
    }
    who = {"o": 1, "r": 2}  # "new" is not on the roster; MP 3 casts no vote
    seats = {1: date(2024, 11, 14), 2: date(2024, 11, 14), 3: date(2024, 11, 14)}
    last = portal.last_cast(ballots, who)
    held = {1: [("X", date(2024, 11, 14), None)]}

    def rows(vote_id):
        listed = portal.member_rows(ballots[vote_id], who, seats, last, held)
        return {mp_id: (choice, fraction) for _, mp_id, choice, fraction in listed}

    # 2 votes again on day 3, so on day 2 they were a member who did not vote
    assert rows(-2) == {1: ("uz", "X"), 2: ("nebalsavo", None)}
    # 1 never votes after day 2: they may have left, so nothing is said
    assert rows(-3) == {2: ("uz", None)}
    assert not rows(-1).keys() & {3}
    # a vote cast earlier the same day shows the seat was held that day
    evening = ballot(2, {"r": "uz"})
    evening.voted_at += timedelta(hours=5)
    listed = portal.member_rows(evening, who, seats, last, held)
    assert (-2, 1, "nebalsavo", "X") in listed


def test_the_fraction_is_unknown_on_the_day_of_a_switch():
    day = date(2026, 3, 10)
    held = [("X", date(2024, 11, 14), day), ("Y", day, None)]
    assert portal.fraction_on(held, day) is None
    assert portal.fraction_on(held, day - timedelta(days=1)) == "X"
    assert portal.fraction_on(held, day + timedelta(days=1)) == "Y"


def test_a_cut_or_broken_answer_is_not_complete(monkeypatch):
    monkeypatch.setattr(portal, "LIMIT", 2)
    assert portal.complete('{"_data": [1]}')
    assert not portal.complete('{"_data": [1, 2]}')
    assert not portal.complete("<html>")
    assert not portal.complete('{"errors": []}')
