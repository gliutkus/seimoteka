"""Finding new stenograms with the document search of e-seimas, and noticing when it
stops working."""

from datetime import date, datetime

import pytest

from ingest import eseimas, http, portal, stenograms

GUID = "53504b40fae211f18945f85c0859be65"
TODAY = date(2026, 12, 19)
PANE = "x:contentForm:searchParamPane"
DATES = f"{PANE}:j:adoptionDateInterval"
FORM = f"""<html><body><form id="x:contentForm" action="/portal/documentSearch/lt?b=1">
<input type="hidden" name="jakarta.faces.ViewState" value="first"/>
<input type="text" name="{DATES}:paramAdoptionDateFrom:calendar_input"/>
<input type="text" name="{DATES}:j_id_3x:calendar_input"/>
<select name="{PANE}:j:sortDropdown_input"><option value=""></option>
  <option value="clsDHSSort.7">Stenograma</option>
  <option value="clsDHSSort.8">Stenogramų leidinys</option></select>
<button name="{PANE}:searchButton">Ieškoti</button>
</form></body></html>"""


def row(number: int, day: str, guid: str = GUID, title: str = "") -> str:
    title = title or f"Lietuvos Respublikos Seimo posėdžio Nr.{number} stenograma"
    return (
        f'<tr data-ri="0" data-rk="{guid}"><td>1</td><td>Stenograma</td>'
        f'<td><a href="/x">{title}</a> Parengė:</td><td>{number}</td>'
        f"<td><span>{day}</span></td><td>Parengtas</td></tr>"
    )


def panel(*rows: str, total: int | None = None) -> str:
    count = len(rows) if total is None else total
    return f"<table>{''.join(rows)}</table><script>rowCount:{count}</script>"


def answer(results: str, state: str = "next") -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?><partial-response><changes>'
        f'<update id="x:contentForm:resultsPanel"><![CDATA[{results}]]></update>'
        f'<update id="j:jakarta.faces.ViewState:1"><![CDATA[{state}]]></update>'
        "</changes></partial-response>"
    )


class Site:
    """e-seimas: the form, then `answers(since, until)` as search results."""

    def __init__(self, monkeypatch, answers, form=FORM):
        self.posts = []

        def send(method, url, *, data=None, **kwargs):
            assert kwargs["delay"] >= 4
            if method == "GET":
                return self.page(form)
            self.posts.append(data)
            since = data.get(f"{DATES}:paramAdoptionDateFrom:calendar_input")
            until = data.get(f"{DATES}:j_id_3x:calendar_input")
            if not since:
                return self.page(answer("", "second"))
            return self.page(answer(answers(since, until)))

        monkeypatch.setattr(eseimas, "send", send)

    @staticmethod
    def page(text):
        return type("Response", (), {"text": text})()


def test_a_search_chooses_the_type_then_asks_for_the_dates(monkeypatch):
    site = Site(monkeypatch, lambda since, until: panel(row(217, "2026-12-17")))
    found = eseimas.Search().between(date(2026, 12, 1), TODAY)
    url = f"https://e-seimas.lrs.lt/portal/legalAct/lt/TAK/{GUID}"
    assert found == [eseimas.Found(217, date(2026, 12, 17), url)]
    chosen, searched = site.posts
    assert chosen[f"{PANE}:j:sortDropdown_input"] == "clsDHSSort.7"
    assert chosen["jakarta.faces.ViewState"] == "first"
    assert searched["jakarta.faces.ViewState"] == "second"


def test_a_long_period_is_split_and_so_are_results_that_do_not_fit(monkeypatch):
    def answers(since, until):
        if since == until == "2026-12-01":
            return panel(row(1, since))
        return panel(total=0) if since > "2026-12-01" else panel(total=25)

    site = Site(monkeypatch, answers)
    found = eseimas.Search().between(date(2026, 12, 1), TODAY)
    assert [f.number for f in found] == [1]
    assert len(site.posts) > 3


@pytest.mark.parametrize(
    "results",
    [
        "<p>Nauja paieška</p>",  # no table
        panel(row(217, "2026-12-17", title="Kitas dokumentas")),
        panel(row(217, "gruodžio 17")),
        panel(row(217, "2026-12-17", guid="217")),
    ],
)
def test_an_unknown_answer_is_an_error_not_an_empty_list(results):
    with pytest.raises(eseimas.SearchChanged):
        eseimas.read_results(results)


def test_an_unknown_form_is_an_error(monkeypatch):
    for old, new in (
        ("contentForm", "other"),
        ("sortDropdown", "type"),
        (">Stenograma<", ">Kita<"),
        ("searchButton", "go"),
        ("paramAdoptionDateFrom", "from"),
    ):
        Site(monkeypatch, None, form=FORM.replace(old, new))
        with pytest.raises(eseimas.SearchChanged):
            eseimas.Search()


@pytest.mark.parametrize(
    ("printed", "kind", "day"),
    [
        ("VAKARINIO posėdžio NR. 217", "Vakarinis posėdis", "17 d."),
        ("RYTINIO posėdžio Nr. 217", "Rytinis posėdis", "17 d."),
        ("NENUMATYTO posėdžio NR. 217", "Nenumatytas posėdis", "17 d."),
        ("SESIJOS posėdžio NR. 217", "Posėdis", "17 d."),
        ("VAKARINIO posėdžio NR. 217", "Vakarinis posėdis", "17–18 d."),
    ],
)
def test_the_heading_names_the_sitting(printed, kind, day):
    document = (
        f"<html><style>{'p {} ' * 9000}</style><p>Negalutinis&nbsp;variantas</p>"
        f"<p>{printed}</p><p>STENO&shy;GRAMA</p><p>2026 m. gruodžio {day}</p></html>"
    )
    assert eseimas.heading(document) == {
        "number": "217",
        "kind": kind,
        "date": "2026-12-17",
    }
    assert stenograms.is_draft(document)
    assert not stenograms.is_draft(document.replace("Negalutinis", ""))


def test_listed_stenograms_join_the_ones_lrs_lt_lists(tmp_path, monkeypatch):
    class Record:
        sittings = [
            {
                "id": -1,
                "number": "179",
                "kind": "Rytinis posėdis",
                "starts_at": datetime(2026, 9, 15, 10, tzinfo=eseimas.VILNIUS),
                "stenogram_url": "a",
            }
        ]

    listing = tmp_path / "listed.json"
    monkeypatch.setattr(stenograms, "read_record", Record)
    monkeypatch.setattr(stenograms, "LISTING", listing)
    assert len(stenograms.stenogram_sittings()) == 1
    listing.write_text(
        '[{"url": "a", "number": "179", "kind": "x", "date": "2026-09-15"},'
        ' {"url": "b", "number": "180", "kind": "Posėdis", "date": "2026-09-17"}]'
    )
    known, new = stenograms.stenogram_sittings()
    assert known["id"] == -1
    assert (new["id"], new["number"]) == (None, "180")
    assert "2026-09-17" in stenograms.title_of(new)
    assert "negalutinis" in stenograms.title_of({**new, "draft": True})


def test_a_text_cached_by_a_run_that_failed_is_still_listed(tmp_path, monkeypatch):
    """The next run lists it without downloading it again; an unreadable text is
    left out of the list, so the update reports its sitting as missing."""
    url = "https://e-seimas.lrs.lt/portal/legalAct/lt/TAK/"
    body = (
        "<html><body><p>RYTINIO posėdžio NR. 194 STENOGRAMA 2026 m. spalio 20 d.</p>"
        '<p class="Roman"><b>J. OLEKAS</b> (LSDPF). Labas.</p></body></html>'
    )
    cached = {stenograms.text_url(url + "a"): body}
    asked, searched = [], []

    def fetch(address, *, force=False, offline=False, **kwargs):
        if force:
            asked.append(address[-2])
        return cached.get(address)

    class Search:
        def between(self, start, end):
            searched.append((start, end))
            if start != date(2026, 8, 1):
                return []
            day = date(2026, 10, 20)
            return [
                eseimas.Found(194, day, url + "a"),
                eseimas.Found(195, day, url + "b"),
            ]

    old = {
        "number": "179",
        "stenogram_url": url + "c",
        "starts_at": datetime(2026, 9, 15, tzinfo=eseimas.VILNIUS),
    }
    cached[stenograms.text_url(url + "c")] = body
    for name in ("LOCK", "LISTING", "STATUS"):
        monkeypatch.setattr(stenograms, name, tmp_path / name)
    monkeypatch.setattr(stenograms, "stenogram_sittings", lambda: [old])
    monkeypatch.setattr(stenograms, "fetch", fetch)
    monkeypatch.setattr(eseimas, "fetch", fetch)
    monkeypatch.setattr(eseimas, "Search", Search)
    # a gap older than the usual overlap is searched too, and once for near days
    result = eseimas.harvest([date(2026, 8, 3), date(2026, 8, 1), date(2026, 9, 1)])
    assert searched[0][0] == date(2026, 8, 16)
    assert searched[1:] == [(date(2026, 8, 1), date(2026, 8, 15))]
    assert [s["number"] for s in stenograms.listed()] == ["194"]
    assert asked == ["b"]
    assert result["failed"] == [url + "b"]


# -------------------------------------------------------------------- check

VOTES = [
    {"balsavimo_pradzia": "2026-12-08T10:00:00", "posedzio_nr": 210},
    {"balsavimo_pradzia": "2026-12-08T11:00:00", "posedzio_nr": None},
    {"balsavimo_pradzia": "2026-12-17T10:00:00", "posedzio_nr": 216},
]


@pytest.fixture
def working(monkeypatch):
    """A search that finds the known sittings and one of 8 December."""

    class Search:
        numbers = {178, 179, 180, 181, 210}

        def between(self, start, end):
            return [eseimas.Found(n, date(2026, 12, 8), "u/v/w") for n in self.numbers]

    monkeypatch.setattr(eseimas, "Search", Search)
    monkeypatch.setattr(eseimas, "fetch", lambda *a, **kw: "text")
    monkeypatch.setattr(stenograms, "readable", lambda body: True)
    monkeypatch.setattr(eseimas, "heading", lambda body: {"number": "210"})
    monkeypatch.setattr(portal, "get", lambda *a, **kw: VOTES)
    return Search


def test_the_check_is_silent_while_all_is_well(working):
    assert eseimas.problems(TODAY) == []  # 216 is two days old: not late yet


def test_the_check_names_a_sitting_without_a_stenogram(working):
    working.numbers = {178, 179, 180, 181}
    assert eseimas.problems(TODAY) == [
        "Sitting 210 was on 2026-12-08, but no stenogram was found."
    ]


def test_the_check_notices_a_search_that_silently_finds_nothing(working):
    working.numbers = set()
    [problem] = eseimas.problems(TODAY)
    assert "has changed" in problem


@pytest.mark.parametrize(
    ("error", "says"),
    [
        (http.Blocked("x"), "blocking"),
        (eseimas.NoAnswer("x"), "did not answer"),
        (eseimas.SearchChanged("x"), "has changed"),
    ],
)
def test_the_check_says_why_the_search_failed(working, monkeypatch, error, says):
    def broken():
        raise error

    monkeypatch.setattr(eseimas, "Search", broken)
    [problem] = eseimas.problems(TODAY)
    assert says in problem


def test_a_failed_check_writes_its_report_and_fails(working, tmp_path):
    working.numbers = set()
    report = tmp_path / "report.md"
    with pytest.raises(SystemExit) as stop:
        eseimas.main(["check", "--report", str(report)])
    assert stop.value.code == 1
    assert "has changed" in report.read_text("utf-8")


def test_another_document_type_is_chosen_and_its_results_paged(monkeypatch):
    site = Site(monkeypatch, lambda since, until: panel(total=70))
    search = eseimas.Search("Stenogramų leidinys")
    search.submit(TODAY, TODAY)
    search.page(50)
    chosen, _, paged = site.posts
    assert chosen[f"{PANE}:j:sortDropdown_input"] == "clsDHSSort.8"
    table = "x:contentForm:resultsTable"
    assert paged["jakarta.faces.source"] == table
    assert (paged[f"{table}_first"], paged[f"{table}_rows"]) == ("50", "50")
