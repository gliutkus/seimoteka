"""Explanatory notes: listed by the e-seimas document search, split by their own
headings, and found by the document search tool."""

from datetime import date

import pytest
from psycopg.types.json import Jsonb

from ingest import notes
from ingest.bills import chunks_of
from ingest.eseimas import SearchChanged
from rag import toolkit
from tests.test_agent import agent_with, bot, call, db, retrieval  # noqa: F401

GUID = "66c94210f2c911f19c7ded9c3cba75ff"

# Paragraphs as e-seimas serves them, cut short, in the order of the notes they are
# from; the submitters' names are replaced.
#
# XVP-185: a bold heading 1, whose answer is a list numbered 1 and 2 in plain type.
LISTS = """<html><head><style>p {margin:0in}</style></head><body><div>
<p><b>SOCIALINIŲ PASLAUGŲ ĮSTATYMO NR. X-493 PAKEITIMO ĮSTATYMO NR. XIV-2357</b></p>
<p><b>AIŠKINAMASIS RAŠTAS</b></p>
<p class="MsoNormalCxSpMiddle"><b><span lang="LT">1. Įstatymo
projekto rengimą paskatinusios priežastys, parengto projekto tikslai ir
uždaviniai </span></b></p>
<p class="MsoListParagraphCxSpFirst"><span>1.<span>      </span></span><span>Tobulinti
esamą teisinį reguliavimą.</span></p>
<p class="MsoListParagraphCxSpLast"><span>2.<span>      </span></span><span>Suvienodinti
21 straipsnio 6<sup>1</sup> dalies 2 punkto taikymo išimtis.</span></p>
<p><b><span>2. Įstatymo projekto iniciatoriai ir rengėjai</span></b></p>
<p>Seimo narys Vardenis Pavardenis.</p>
</div></body></html>"""

# XVP-186: heading 3 is numbered in plain type; XVP-188 and XVP-191: the endings.
PLAIN_NUMBER = """<html><body>
<p><b>AIŠKINAMASIS RAŠTAS</b></p>
<p><b>2. Įstatymo projekto iniciatoriai ir rengėjai:</b></p>
<p>Seimo narys Vardenis Pavardenis.</p>
<p class="MsoListParagraphCxSpMiddle"><span>3.<span>   </span></span><b><span>Kaip
šiuo metu yra reguliuojami teisiniai santykiai: </span></b></p>
<p>Bauda skiriama eurais.</p>
<p><span>5. Numatomo teisinio reguliavimo poveikio vertinimo rezultatai</span></p>
<p>Neigiamų pasekmių nenumatoma.</p>
<p><b>6. Kokią įtaką priimtas įstatymas turės kriminogeninei situacijai</b></p>
<p>Neturės.<a href="#_ftn1">[1]</a></p>
<p>________________</p>
<p><span>Teikia Seimo nariai: </span></p>
<p>Vardenė Pavardenė</p>
<p class="MsoFootnoteText"><a href="#_ftnref1">[1]</a> Nacionalinė Šeimos Taryba
(2022).</p>
</body></html>"""

# XVP-41: the third question is numbered 2 again.
REPEATED = """<html><body>
<p><b>1. Įstatymo projekto rengimą paskatinusios priežastys</b></p><p>Viena.</p>
<p><b>2. Įstatymo projekto iniciatoriai ir rengėjai</b></p><p>Dvi.</p>
<p><b>2. Kaip šiuo metu yra reguliuojami teisiniai santykiai</b></p><p>Trys.</p>
<p><b>4. Kokios siūlomos naujos teisinio reguliavimo nuostatos</b></p><p>Keturios.</p>
</body></html>"""

# XVP-191: a table; XVP-1587: the title is an <h1>.
TABLE = """<html><body><h1><span lang="LT">AIŠKINAMASIS
RAŠTAS</span></h1>
<p><b>1. Įstatymų projektų rengimą paskatinusios priežastys</b></p>
<table><tr><td><p>Etapas</p></td><td><p>Objektų skaičius, vnt.</p></td></tr>
<tr><td><p><b>Viso</b></p></td><td><p><b>1 748 798 </b></p></td></tr></table>
<p>Rinka atveriama etapais.</p></body></html>"""


def row(number: str, *, guid: str = GUID, by: str = "Seimo narys V. Pavardenis") -> str:
    return (
        f'<tr data-rk="{guid}"><td><div></div></td><td>52</td>'
        "<td>Aiškinamasis raštas</td>"
        f'<td><a href="/portal/legalAct/lt?documentId={guid}">AIŠKINAMASIS RAŠTAS dėl '
        f"Šeimynų įstatymo projekto</a>\n <br>Parengė: {by}</td>"
        f"<td> {number} </td><td><span>2026-12-08</span></td><td>Parengtas</td></tr>"
    )


def test_a_result_row_gives_the_bill_version_the_note_is_registered_under():
    assert notes.read_rows(row("XVP-1943(2)")) == [
        {
            "kind": notes.KIND,
            "url": f"https://e-seimas.lrs.lt/portal/legalAct/lt/TAK/{GUID}",
            "bill": "XVP-1943(2)",
            "registered": "2026-12-08",
            "title": "AIŠKINAMASIS RAŠTAS dėl Šeimynų įstatymo projekto",
            "submitted_by": "Seimo narys V. Pavardenis",
        }
    ]
    with pytest.raises(SearchChanged):
        notes.read_rows(row("XVP-1", guid="other"))


class Search:
    """The search form: a first answer, then pages of the results table."""

    def __init__(self, total: int, served: int | None = None):
        self.rows = [row(f"XVP-{k}", guid=f"{k:032x}") for k in range(served or total)]
        self.total, self.asked = total, []

    def submit(self, start, end):
        return "".join(self.rows[:20]) + f"<script>rowCount:{self.total}</script>"

    def page(self, first):
        self.asked.append(first)
        return "".join(self.rows[first : first + 50])


def test_results_that_do_not_fit_are_read_page_by_page_and_counted():
    day = date(2026, 12, 8)
    few, many = Search(20), Search(120)
    assert len(notes.list_window(few, day, day)) == 20 and few.asked == []
    assert len(notes.list_window(many, day, day)) == 120
    assert many.asked == [0, 50, 100]
    with pytest.raises(SearchChanged):  # a page came back short
        notes.list_window(Search(120, served=119), day, day)


def test_a_stray_document_of_another_type_is_left_out_but_not_many(capsys):
    day = date(2026, 12, 8)
    search = Search(20)
    search.rows[3] = search.rows[3].replace(notes.KIND, "Pažyma")
    kept = notes.list_window(search, day, day)
    assert len(kept) == 19 and "kind" not in kept[0]
    assert "Pažyma" in capsys.readouterr().out
    search.rows[4] = search.rows[4].replace(notes.KIND, "Pažyma")
    with pytest.raises(SearchChanged):  # the search lost its type filter
        notes.list_window(search, day, day)


def test_notes_of_agenda_bills_are_kept_in_any_version_and_others_left_out():
    listed = [{"bill": b} for b in ("XVP-9", "XVP-9(2)", "XVP-90", "26-16018")]
    kept = notes.of_agenda(listed, {"XVP-9(3)": []})
    assert [n["bill"] for n in kept] == ["XVP-9", "XVP-9(2)"]


def test_a_sample_is_spread_over_the_list():
    assert notes.spread(list(range(10)), 3) == [0, 3, 6]
    assert notes.spread([1, 2], 3) == [1, 2] == notes.spread([1, 2], None)


def test_a_list_inside_an_answer_is_not_a_heading():
    first, second = notes.parse(LISTS)
    assert first.heading.startswith("1. Įstatymo projekto rengimą paskatinusios")
    assert first.paragraphs == [
        "1. Tobulinti esamą teisinį reguliavimą.",
        "2. Suvienodinti 21 straipsnio 6-1 dalies 2 punkto taikymo išimtis.",
    ]
    assert second.paragraphs == ["Seimo narys Vardenis Pavardenis."]


def test_a_plain_heading_fills_a_gap_and_the_ending_is_set_apart():
    sections = notes.parse(PLAIN_NUMBER)
    assert [s.heading.split(" ")[0] for s in sections] == [
        "2.",
        "3.",
        "5.",
        "6.",
        "Teikia",
        "Išnašos",
    ]
    assert sections[3].paragraphs == ["Neturės.[1]"]
    assert sections[4].paragraphs == ["Seimo nariai", "Vardenė Pavardenė"]
    assert sections[5].paragraphs == ["[1] Nacionalinė Šeimos Taryba (2022)."]


def test_a_heading_with_the_number_of_the_one_before_it_counts():
    sections = notes.parse(REPEATED)
    assert [s.paragraphs for s in sections] == [["Viena."], ["Dvi."], ["Trys."]] + [
        ["Keturios."]
    ]


def test_a_table_row_is_one_line():
    [section] = notes.parse(TABLE)
    assert section.paragraphs == [
        "Etapas | Objektų skaičius, vnt.",
        "Viso | 1 748 798",
        "Rinka atveriama etapais.",
    ]


def test_a_note_without_numbered_headings_is_kept_as_text():
    [section] = notes.parse(
        "<p><b>AIŠKINAMASIS RAŠTAS</b></p><p>Projektu siūloma.</p><p>2025 m.</p>"
    )
    assert (section.heading, section.paragraphs) == (
        "Tekstas",
        ["Projektu siūloma.", "2025 m."],
    )


def test_an_error_page_is_not_a_note():
    assert notes.readable(LISTS)
    assert not notes.readable("<html><body><p>Įvyko klaida</p></body></html>")


def test_notes_are_searched_when_asked_and_a_shared_one_is_shown_once(db):  # noqa: F811
    for doc_id, bill in ((31, "XVP-9"), (32, "XVP-8")):
        note = {"bill": bill, "title": "AIŠKINAMASIS RAŠTAS"}
        title = notes.note_title(note, {bill: [("u", f"Įstatymo projektas {doc_id}")]})
        url = f"https://e-seimas.lrs.lt/portal/legalAct/lt/TAK/{doc_id}"
        db.execute(
            "INSERT INTO documents (id, doc_type, title, source_url) "
            "VALUES (%s, %s, %s, %s)",
            (doc_id, notes.DOC_TYPE, title, url),
        )
        heading, text = chunks_of(notes.parse(LISTS), title, bill)[0]
        db.execute(
            "INSERT INTO chunks (id, document_id, ordinal, content, doc_type, section, "
            "bill_number) VALUES (%s, %s, 0, %s, %s, %s, %s)",
            (doc_id, doc_id, text, notes.DOC_TYPE, heading, bill),
        )
    db.execute(
        "INSERT INTO chunks (id, document_id, ordinal, content, doc_type) "
        "SELECT 40 + n, 1, 40 + n, 'Upės valomos.', 'stenogram' "
        "FROM generate_series(1, 9) n"
    )
    retrieval.refresh_stats(db)
    query, kind = "reguliavimo tobulinimas paskatinusios", [notes.DOC_TYPE]
    agent = agent_with(
        db,
        call("search_documents", query=query, doc_types=kind),
        call("search_documents", query=query, doc_types=kind, bill="XVP-8"),
        call("search_documents", query=query),
        "Radau.",
    )
    events = bot.run(agent, [], "?")
    either, exact, default = (
        e["artifact"]["passages"] for e in events if e["type"] == "tool_result"
    )
    assert len(either) == 1
    [only] = exact
    assert only["bill_number"] == "XVP-8"
    assert only["source_url"].endswith("/TAK/32")
    assert default == []  # like bills, not searched unless asked for


def test_short_answers_share_one_passage_and_empty_ones_are_dropped():
    long = notes.Section("1. Tikslai", ["Tobulinti esamą teisinį reguliavimą. " * 5])
    initiator = notes.Section("2. Iniciatoriai", ["Seimo narys Vardenis Pavardenis."])
    sections = [long, initiator, notes.Section("3. Išlaidos", ["Nėra."])]
    sections.append(notes.Section("4. Kita", []))
    assert notes.grouped(sections) == [
        long,
        notes.Section(
            notes.SHORT_ANSWERS,
            [
                "2. Iniciatoriai Seimo narys Vardenis Pavardenis.",
                "3. Išlaidos Nėra.",
            ],
        ),
    ]


def test_one_text_filed_under_several_bills_is_one_note_and_found_by_each(db):  # noqa: F811
    def filed(bill, day="2026-12-08", html=LISTS):
        return {"bill": bill, "registered": day}, notes.parse(html)

    texts = [filed("XVP-7"), filed("XVP-8(2)"), filed("XVP-9", day="2026-12-09")]
    texts.append(filed("XVP-10", html=TABLE))
    found = notes.shared(texts, {"XVP-8(2)": []})
    assert [(note["bill"], numbers) for note, _, numbers in found] == [
        ("XVP-8(2)", ["XVP-7", "XVP-8(2)"]),
        ("XVP-9", ["XVP-9"]),
        ("XVP-10", ["XVP-10"]),
    ]

    db.execute(
        "INSERT INTO documents (id, doc_type, title, source_url, metadata) "
        "VALUES (31, %s, 'Raštas', 'u', %s)",
        (notes.DOC_TYPE, Jsonb({"bills": ["XVP-7", "XVP-8(2)"]})),
    )
    db.execute(
        "INSERT INTO chunks (id, document_id, ordinal, content, doc_type, bill_number) "
        "VALUES (31, 31, 0, 'Upės valomos dažniau.', %s, 'XVP-8(2)')",
        (notes.DOC_TYPE,),
    )
    retrieval.refresh_stats(db)
    for bill, count in (("XVP-7", 1), ("XVP-8", 1), ("XVP-7(2)", 0), ("XVP-70", 0)):
        hits = retrieval.search(db, "dažniau", types=[notes.DOC_TYPE], bill=bill)
        assert len(hits) == count, bill
    [hit] = retrieval.search(db, "dažniau", types=[notes.DOC_TYPE])
    shown = toolkit.passage(hit)
    assert shown["same_note_filed_for_bills"] == ["XVP-7", "XVP-8(2)"]
