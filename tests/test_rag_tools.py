from datetime import UTC, date, datetime
from uuid import uuid4

import psycopg
import pytest

from ingest.config import DATABASE_URL
from ingest.names import normal
from rag import tools
from rag.people import find_mps, rank_mps

PEOPLE = [
    (1, "Remigijus", "Žemaitaitis", "Remigijus Žemaitaitis"),
    (2, "Aidas", "Gedvilas", "Aidas Gedvilas"),
    (3, "Martynas", "Gedvilas", "Martynas Gedvilas"),
    (4, "Viktorija", "Čmilytė-Nielsen", "Viktorija Čmilytė-Nielsen"),
    (5, "Martynas", "Katelynas", "Martynas Katelynas"),
    (6, "Paulius", "Visockas", "Paulius Visockas"),
    (7, "Rimas Jonas", "Jankūnas", "Rimas Jonas Jankūnas"),
]


def names(text: str) -> list[str]:
    return [c.full_name for c in rank_mps(normal(text).split(), PEOPLE)]


def test_mps_are_found_in_any_case_and_ambiguity_is_kept():
    assert names("kaip balsavo Žemaitaičio frakcija") == ["Remigijus Žemaitaitis"]
    assert names("zemaitaitis") == ["Remigijus Žemaitaitis"]
    assert names("Gedvilas") == ["Aidas Gedvilas", "Martynas Gedvilas"]
    assert names("Martyno Gedvilo balsai") == ["Martynas Gedvilas"]
    assert names("Čmilytės-Nielsen") == ["Viktorija Čmilytė-Nielsen"]
    assert names("kaip balsavo seimas") == []


def test_each_surname_is_resolved_by_the_given_name_beside_it():
    both = ["Aidas Gedvilas", "Martynas Gedvilas"]
    # One person's full name does not hide another person's bare surname.
    assert names("Remigijus Žemaitaitis ir Gedvilas") == [
        "Remigijus Žemaitaitis",
        *both,
    ]
    assert names("Gedvilo ir Remigijaus Žemaitaičio") == [
        "Remigijus Žemaitaitis",
        *both,
    ]
    # Nor does a given name that belongs to somebody else decide it.
    assert names("Martynas Katelynas ir Gedvilas") == [*both, "Martynas Katelynas"]
    assert names("Gedvilas, Martynas Katelynas") == [*both, "Martynas Katelynas"]
    assert names("Martynas Petraitis ir Gedvilas") == both
    # A given name beside the surname decides it, on either side.
    assert names("Martynas Katelynas ir Aidas Gedvilas") == [
        "Aidas Gedvilas",
        "Martynas Katelynas",
    ]
    assert names("Gedvilas Aidas") == ["Aidas Gedvilas"]
    assert names("Aido Gedvilo ir Martyno Gedvilo") == both
    assert names("Aidas Gedvilas. Ką dar sakė Gedvilas?") == ["Aidas Gedvilas"]


def test_a_namesake_of_an_mp_is_not_taken_for_them():
    for text in ("Artūras Visockas", "Martynas Visockas"):
        [found] = rank_mps(normal(text).split(), PEOPLE)
        assert (found.given_name_matched, found.other_words) == (False, True)
    for text in ("Rimas Jankūnas", "R. J. Jankūno", "Jono Jankūno", "Jankūnas"):
        [found] = rank_mps(normal(text).split(), PEOPLE)
        assert found.given_name_matched or not found.other_words


@pytest.fixture
def db():
    try:
        conn = psycopg.connect(DATABASE_URL, autocommit=True, connect_timeout=2)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable")
    schema = f"test_{uuid4().hex[:8]}"
    try:
        conn.execute(f"CREATE SCHEMA {schema}")
        for table in ("mps", "votes", "mp_votes", "agenda_items", "agenda_lines"):
            conn.execute(
                f"CREATE TABLE {schema}.{table} "
                f"(LIKE public.{table} INCLUDING DEFAULTS INCLUDING GENERATED)"
            )
        conn.execute(f"SET search_path TO {schema}, public")
        yield conn
    finally:
        conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        conn.close()


def test_a_former_name_finds_the_mp_by_the_name_of_today(db):
    for row in (
        (12253, "Jaroslaw", "Narkiewicz"),
        (84599, "Dalia", "Asanavičiūtė-Gružauskienė"),
        (3, "Robert", "Puchovič"),
    ):
        db.execute(
            "INSERT INTO mps (id, term_id, first_name, last_name, date_from) "
            "VALUES (%s, 10, %s, %s, '2024-11-14')",
            row,
        )
    for text, person in (
        ("Jaroslav Narkevič", 12253),
        ("Narkevičiaus", 12253),
        ("Narkiewicz", 12253),
        ("Dalia Asanavičiūtė", 84599),
        ("Dalios Asanavičiūtės-Gružauskienės", 84599),
        ("Puchovičiui", 3),
    ):
        [found] = find_mps(db, text)
        assert (found.id, found.other_words) == (person, False), text
    assert find_mps(db, "Jaroslav Narkevič")[0].full_name == "Jaroslaw Narkiewicz"


VOTE_SQL = (
    "INSERT INTO votes (id, term_id, voted_at, question, total_voted, total_for, "
    "total_against, total_abstain, total_members, source_url, page_url) "
    "VALUES (%s, 10, %s, 'Klausimas', %s, %s, %s, %s, 141, 'x', 'y')"
)
CHOICE_SQL = (
    "INSERT INTO mp_votes (vote_id, mp_id, choice, fraction_abbrev) "
    "VALUES (%s, %s, %s, 'X')"
)


def seed(conn):
    at = datetime(2025, 9, 10, 10, 0, tzinfo=UTC)
    for vote_id, tally in ((-1, (3, 2, 1, 0)), (-2, (2, 2, 0, 0)), (-3, (1, 1, 0, 0))):
        conn.execute(VOTE_SQL, (vote_id, at, *tally))
    choices = {  # members A, B, C of fraction X
        -1: ("uz", "uz", "pries"),
        -2: ("uz", "nebalsavo", "uz"),
        -3: ("uz", "nebalsavo", "nebalsavo"),
    }
    for vote_id, row in choices.items():
        for mp_id, choice in enumerate(row, 1):
            conn.execute(CHOICE_SQL, (vote_id, mp_id, choice))


def test_agreement_counts_only_votes_where_both_voted(db):
    seed(db)
    result = tools.voting_agreement(db, 1, 3)
    assert result["both_voted"] == 2
    assert result["same_choice"] == 1
    assert result["only_one_voted"] == 1
    assert result["agreement"] == 0.5


def test_cohesion_and_participation(db):
    seed(db)
    result = tools.fraction_cohesion(db, "X")
    # vote -1: 2 of 3 cast the majority choice; vote -2: 2 of 2; vote -3 has a
    # single voter and is left out of the average
    assert result["votes_with_two_or_more_voting"] == 2
    assert result["cohesion"] == pytest.approx((2 / 3 + 1) / 2, abs=0.001)
    assert result["unanimous"] == 1
    assert result["participation"] == pytest.approx(6 / 9, abs=0.001)


def test_record_lists_every_choice_including_not_voting(db):
    seed(db)
    assert [r["choice"] for r in tools.voting_record(db, 2)] == [
        "uz",
        "nebalsavo",
        "nebalsavo",
    ]


def test_alternative_votes_count_motions_a_and_b_as_choices(db):
    db.execute(VOTE_SQL, (-4, datetime(2025, 9, 11, 10, 0, tzinfo=UTC), 3, 2, 1, 0))
    db.execute(
        "UPDATE votes SET kind = 'alternative', formulation_a = 'grąžinti', "
        "formulation_b = 'atmesti' WHERE id = -4"
    )
    for mp_id, choice in enumerate(("a", "a", "b"), 1):
        db.execute(CHOICE_SQL, (-4, mp_id, choice))
    assert tools.fraction_cohesion(db, "X")["cohesion"] == pytest.approx(
        2 / 3, abs=0.001
    )
    assert tools.voting_agreement(db, 1, 2)["agreement"] == 1.0
    assert tools.voting_agreement(db, 1, 3)["agreement"] == 0.0
    [row] = tools.voting_record(db, 3)
    assert (row["choice"], row["kind"], row["formulation_b"]) == (
        "b",
        "alternative",
        "atmesti",
    )


def test_votes_are_found_without_a_member(db):
    seed(db)
    found = tools.find_votes(db, topic="klausimas")
    assert sorted(r["vote_id"] for r in found) == [-3, -2, -1]
    by_id = {r["vote_id"]: r for r in found}
    assert (by_id[-1]["total_for"], by_id[-1]["total_against"]) == (2, 1)
    assert tools.find_votes(db, bill="XVP-9") == []


def test_date_bounds_convert_inclusive_vilnius_days_to_sargable_timestamps():
    from datetime import date

    since_ts, until_ts = tools._date_bounds(date(2025, 6, 16), date(2025, 6, 16))
    assert since_ts.isoformat() == "2025-06-16T00:00:00+03:00"
    assert until_ts.isoformat() == "2025-06-17T00:00:00+03:00"
    assert tools._date_bounds(None, None) == (None, None)


def test_nothing_is_said_of_a_member_after_the_last_day_they_are_listed(db):
    from rag.toolkit import silent_after

    def vote(vote_id, day, source, members):
        at = datetime(2026, 10, day, 10, 0, tzinfo=UTC)
        db.execute(VOTE_SQL, (vote_id, at, 1, 1, 0, 0))
        db.execute(
            "UPDATE votes SET record_source = %s WHERE id = %s", (source, vote_id)
        )
        for mp_id in members:
            db.execute(CHOICE_SQL, (vote_id, mp_id, "uz"))

    vote(-11, 1, "seimas", (1, 2))
    assert not silent_after(db, 2, "Antras", None)  # no portal votes yet
    vote(-12, 6, "portal", (1,))
    assert not silent_after(db, 1, "Pirmas", None)
    [note] = silent_after(db, 2, "Antras", None)
    assert "after 2026-10-01" in note and "never say they did not vote" in note
    assert silent_after(db, 2, "Antras", date(2026, 10, 6))
    assert not silent_after(db, 2, "Antras", date(2026, 10, 1))
