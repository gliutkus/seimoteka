"""Explanations of votes: what may be quoted, what is refused, and what is stored."""

import pytest
from langchain.messages import AIMessage

from rag import explain
from rag.explain import Claim, Explanation, Quote, Source, Verdict, Verdicts

RECORD = "Klausimas: Nutarimo projektas\nBalsuota: dėl šio nutarimo priėmimo"
SAID = "Auditą reikia atlikti iki spalio 5 d., nes duomenys nutekėjo."
SOURCES = [
    Source(0, "vote", "Rezultatai", "2026-09-17", "https://x/0", RECORD),
    Source(1, "debate", "S", "2026-09-17", "https://x/1", SAID, "O. TESTĖ", 1),
    Source(
        2, "debate", "S", "2026-09-17", "https://x/2", SAID, "J. VEDĖJAS", 2, chair=True
    ),
    Source(3, "debate", "S", "2026-09-17", "https://x/3", SAID, "P. KITAS", 3),
]


def claim(lt="Reikia audito.", en="An audit is needed.", source=1, text=SAID):
    return Claim(lt=lt, en=en, quotes=[Quote(source=source, text=text)])


def written(**parts) -> Explanation:
    blank = dict.fromkeys(explain.ONE) | {name: [] for name in explain.MANY}
    return Explanation(**(blank | parts))


def test_a_quotation_must_be_in_the_source_it_names():
    assert explain.verified(claim(), SOURCES)[1] is None
    # Quotation marks, dashes, case and spacing do not count; words do.
    assert explain.verified(claim(text="„auditą  reikia ATLIKTI“"), SOURCES)[1] is None
    for wrong in (
        claim(text="Auditą būtina atlikti iki spalio 5 d."),
        claim(source=0),
        claim(source=9),
        claim(source=-1),
        claim(text="Auditą"),
    ):
        kept, problem = explain.verified(wrong, SOURCES)
        assert kept.quotes == [] and "letter for letter" in problem


@pytest.mark.parametrize(
    ("lt", "en", "reason"),
    [
        ("Auditas iki spalio 6 d.", "By 6 October.", "number 6"),
        ("Reikia audito.", "She wants an audit.", "he or she"),
        ("Jis sakė, kad reikia audito.", "An audit is needed.", "he or she"),
        ("Anot jo, reikia audito.", "An audit is needed.", "he or she"),
        ("Šaltiniai nenurodo kainos.", "The cost is open.", "leave out"),
        ("Kaina.", "The record does not say the cost.", "leave out"),
    ],
)
def test_claims_refused_by_rule(lt, en, reason):
    assert reason in explain.verified(claim(lt, en), SOURCES)[1]


def test_an_argument_is_one_members_and_does_not_name_them():
    assert explain.argued(claim(), SOURCES) is None
    assert "debate only" in explain.argued(claim(source=0), SOURCES)
    assert "chairing" in explain.argued(claim(source=2), SOURCES)
    assert "names its speaker" in explain.argued(claim("O. Testė už."), SOURCES)
    two = claim()
    two.quotes.append(Quote(source=3, text=SAID))
    assert "more than one" in explain.argued(two, SOURCES)


def test_the_tally_is_found_however_the_chair_reads_it():
    vote = {"total_for": 96, "total_against": 0, "kind": "standard"}
    assert explain.announces("Balsavo 108: 96 – už, prieš nėra.", vote)
    assert explain.announces("balsavo 108: už – 96", vote)
    assert not explain.announces("už – 9, prieš – 6", vote)
    two = {"total_for": 31, "total_against": 65, "kind": "alternative"}
    assert explain.announces("balsavo 96: 31 – už, 65 – prieš", two)


def run(monkeypatch, replies, refuse=(), gaps=()):
    """explain() with scripted models: the writer gives `replies` in turn, the
    checker refuses the claims whose Lithuanian text is in `refuse`."""
    replies = iter(replies)
    asked = []

    def structured(model, schema, messages, method="function_calling"):
        usage = dict.fromkeys(explain.usage_of(AIMessage("")), 1)
        if schema is Explanation:
            asked.append(messages[-1].content)
            return next(replies), usage
        beside = messages[-1].content.split("CLAIM ")[1:]
        return Verdicts(
            verdicts=[
                Verdict(claim=i, reason="r", supported=not any(r in c for r in refuse))
                for i, c in enumerate(beside)
            ]
        ), usage

    vote = {
        "id": -1,
        "kind": "standard",
        "result": "pritarta",
        "total_for": 2,
        "total_against": 1,
    }
    monkeypatch.setattr(explain, "structured", structured)
    monkeypatch.setattr(explain, "gather", lambda c, v: (vote, SOURCES, list(gaps)))
    return explain.explain(None, -1, writer=object(), checker=object()), asked


SUMMARY = claim("Nutarimas priimtas.", "Adopted.", 0, "dėl šio nutarimo priėmimo")


def test_a_refused_claim_is_corrected_and_the_rest_is_kept(monkeypatch):
    first = written(summary=SUMMARY, supporters=[claim()], critics=[claim("Blogai.")])
    second = written(summary=claim("Kita santrauka."), critics=[claim("Gerai.")])
    result, asked = run(monkeypatch, [first, second], refuse=["Blogai."])
    assert result["summary"]["lt"] == "Nutarimas priimtas."
    assert [c["lt"] for c in result["critics"]] == ["Gerai."]
    assert [d["lt"] for d in result["dropped"]] == ["Blogai."]
    assert "Blogai." in asked[1] and result["gaps"] == []
    assert [s["id"] for s in result["sources"]] == [0, 1]


def test_silence_is_stated_only_after_a_second_look(monkeypatch):
    one_sided = written(summary=SUMMARY, supporters=[claim()])
    result, asked = run(monkeypatch, [one_sided, written()])
    assert len(asked) == 2 and "critics" in asked[1]
    assert result["gaps"] == ["no_critics"]


def test_refused_reasons_are_not_reported_as_silence(monkeypatch):
    bad = written(summary=SUMMARY, supporters=[claim()], critics=[claim("Blogai.")])
    tries = [bad] * (1 + explain.CORRECTIONS)
    result, _ = run(monkeypatch, tries, refuse=["Blogai."])
    assert result["critics"] == [] and result["gaps"] == ["unverified_critics"]
