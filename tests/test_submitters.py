"""Who submits a bill, read from the forms the texts really use. The numbers are the
documents each wording was copied from; the people are named only as signers of
those official texts."""

import pytest

from ingest import submitters
from ingest.submitters import Signer, read, roster_names

ROSTER = [
    (1, "Kęstutis Bilius"),
    (2, "Andrius Bagdonas"),
    (3, "Dalia Asanavičiūtė-Gružauskienė"),
    (4, "Ruslanas Baranovas"),
    (5, "Linas Jonauskas"),
    (6, "Juozas Olekas"),
    (7, "Saulius Luščikas"),
    (8, "Radvilė Morkūnaitė-Mikulėnienė"),
    (9, "Rimas Jonas Jankūnas"),
    (10, "Mindaugas Lingė"),
    (11, "Artūras Zuokas"),
    (12, "Remigijus Motuzas"),
]
NAMES = roster_names(ROSTER)
SIGNED = ["Skelbiu šį Lietuvos Respublikos Seimo priimtą įstatymą."]
SIGNED += ["Respublikos Prezidentas"]


def signers(*lines):
    return [
        (s.printed, s.capacity, s.mp_id) for s in read([*SIGNED, *lines], NAMES).signers
    ]


def test_members_in_lines_numbered_or_with_commas():
    assert signers(
        "Teikia",
        "Seimo nariai:",
        "1. Linas Jonauskas,",
        "42. Radvilė Morkūnaitė –Mikulėnienė",
        "45. Dalia Asanavičiūtė- Gružauskienė",
    ) == [
        ("Linas Jonauskas", "member", 5),
        ("Radvilė Morkūnaitė –Mikulėnienė", "member", 8),
        ("Dalia Asanavičiūtė- Gružauskienė", "member", 3),
    ]
    # XVP-466(2)
    assert signers("Įstatymą teikia Seimo nariai: Artūras Zuokas, Linas Jonauskas") == [
        ("Artūras Zuokas", "member", 11),
        ("Linas Jonauskas", "member", 5),
    ]


@pytest.mark.parametrize(
    "lines",
    [
        ("Teikia Seimo narys Andrius Bagdonas",),  # XIVP-3835
        ("Teikia", "Seimo narys", "Andrius Bagdonas"),
        ("Teikia:", "Andrius Bagdonas"),  # as XVP-194: no capacity given
        ("Teikia", "LR Seimo narys (Parašas) Andrius Bagdonas"),
        ("Teikia", "(Pareigos) (Parašas) (Vardas ir pavardė)", "Andrius Bagdonas"),
    ],
)
def test_one_member(lines):
    assert signers(*lines) == [("Andrius Bagdonas", "member", 2)]


def test_names_side_by_side_without_a_comma():  # XVP-1021
    found = signers("Teikia: Seimo nariai Ruslanas Baranovas Linas Jonauskas")
    assert [mp for _, _, mp in found] == [4, 5]


def test_a_chair_signs_for_the_committee_not_as_a_member():
    # XVP-1486(2): the body on one line, its chair on the next, one signature
    found = read(
        [
            *SIGNED,
            "Teikia",
            "Socialinių reikalų ir darbo komiteto vardu",
            "Komiteto pirmininkas Kęstutis Bilius",
        ],
        NAMES,
    )
    assert found.signers == [
        Signer(
            "Kęstutis Bilius",
            "body",
            "Socialinių reikalų ir darbo komiteto vardu, Komiteto pirmininkas",
            1,
        )
    ]
    assert signers("Teikia", "Aplinkos apsaugos komiteto pirmininkas Linas Jonauskas")[
        0
    ][1:] == ("body", 5)
    # XVP-329(2), XVP-44(2): the committee's name broken over two lines
    assert signers(
        "Teikia",
        "Valstybės valdymo ir savivaldybių",
        "komiteto pirmininkas Kęstutis Bilius",
    ) == [("Kęstutis Bilius", "body", 1)]
    assert signers(
        "Teikia Valstybės valdymo ir savivaldybių",
        "komiteto vardu",
        "Komiteto pirmininkas Kęstutis Bilius",
    ) == [("Kęstutis Bilius", "body", 1)]
    # XVP-1121(2): the chair's name on the next line
    assert signers(
        "Teikia", "Seimo Užsienio reikalų komiteto pirmininkas", "Remigijus Motuzas"
    ) == [("Remigijus Motuzas", "body", 12)]
    # XIVP-3585(2): the committee alone
    assert signers("Teikia", "Seimo Kaimo reikalų komitetas") == [("", "body", None)]


def test_offices_groups_and_other_institutions_are_not_members():
    # XVP-359
    assert signers(
        "Teikia:",
        "TS-LKD frakcijos seniūnas Mindaugas Lingė",
        "Seimo Pirmininko pavaduotoja Radvilė Morkūnaitė-Mikulėnienė",
    ) == [
        ("Mindaugas Lingė", "body", 10),
        ("Radvilė Morkūnaitė-Mikulėnienė", "office", 8),
    ]
    # XVP-6: the form's bracket is left open; XVP-178: a role over two lines
    assert signers("Teikia", "Seimo Pirmininkas (Parašas Juozas Olekas") == [
        ("Juozas Olekas", "office", 6)
    ]
    assert signers(
        "Teikia:",
        "Seimo Pirmininko",
        "pirmasis pavaduotojas Juozas Olekas",
        "PATVIRTINTA",
        "Lietuvos Respublikos Seimo",
    ) == [("Juozas Olekas", "office", 6)]
    # XVP-1562, XVP-756
    for line, name in (
        ("Respublikos Prezidentas Gitanas Nausėda", "Gitanas Nausėda"),
        (
            "Lietuvos Aukščiausiojo Teismo pirmininkė Danguolė Bublienė",
            "Danguolė Bublienė",
        ),
    ):
        assert signers("Projektą teikia:", line) == [(name, "body", None)]


@pytest.mark.parametrize(
    "name",
    [
        "Dalia Asanavičiūtė",  # half of a double surname
        "Rimas Jankūnas",  # a given name missing
        "Arūras Zuokas",  # a misprint
        "Laima Nagienė",  # a member of the previous term
    ],
)
def test_a_name_that_is_not_the_whole_roster_name_is_never_guessed(name):
    assert signers("Teikia", "Seimo nariai", name) == [(name, "member", None)]


def test_two_mps_of_one_name_match_neither():
    names = roster_names([(1, "Jonas Jonaitis"), (2, "Jonas Jonaitis")])
    found = read(["Teikia", "Seimo narys Jonas Jonaitis"], names)
    assert found.signers[0].mp_id is None


def test_a_withdrawn_signature_is_kept_as_withdrawn():  # XVP-106
    found = read(["Teikia", "Saulius Luščikas (atsiėmė parašą 2025-01-23)"], NAMES)
    assert found.signers == [Signer("Saulius Luščikas", "member", None, 7, True)]


def test_an_empty_statement_is_not_the_same_as_none():
    blank = read([*SIGNED, "Teikia", "Seimo nariai"], NAMES)
    assert (blank.statement, blank.role, blank.signers) == ("blank", "Seimo nariai", [])
    assert read([*SIGNED, "Teikia:", "....."], NAMES).statement == "blank"
    assert read(SIGNED, NAMES).statement == "none"
    # The signature line names the President; it does not say he submits the bill.
    assert read(["Respublikos Prezidentas Gitanas Nausėda"], NAMES).statement == "none"


def test_the_words_of_a_law_and_of_an_annex_are_not_submitters():
    assert read(["Teikia savo sprendimą dėl ataskaitos."], NAMES).statement == "none"
    found = read(
        ["Teikia", "Linas Jonauskas", "Lietuvos Respublikos", "Juozas Olekas"], NAMES
    )
    assert [s.mp_id for s in found.signers] == [5]


def test_a_whole_document_is_read_from_its_html():
    html = "".join(
        f"<p>{line}</p>"
        for line in ("Projektas", "Vilnius", *SIGNED, "Teikia", "Andrius Bagdonas")
    )
    found = submitters.read_document(f"<html><body>{html}</body></html>", NAMES)
    assert [s.mp_id for s in found.signers] == [2]


def test_a_former_name_is_the_same_mp():
    names = roster_names([(12253, "Jaroslaw Narkiewicz"), (5, "Linas Jonauskas")])
    assert names["jaroslav narkevic"] == names["jaroslaw narkiewicz"] == 12253
