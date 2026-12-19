"""How an answer is cut into statements and set beside its sources, and the spoiled
copies the check is measured on."""

import json

from evaluation import support as measure
from rag import prompts, support

VOTE = "https://www.lrs.lt/balsavimas/-1"
BILL = "https://e-seimas.lrs.lt/projektas/2"
RESULTS = [
    (
        "voting_record",
        json.dumps(
            {
                "mp": "Rima Baškienė",
                "votes": [{"choice": "b", "source": VOTE}],
                "choices": {"b": "voted for motion B"},
            }
        ),
    ),
    (
        "search_documents",
        json.dumps(
            {"passages": [{"content": "Įsigalioja spalio 1 d.", "source_url": BILL}]}
        ),
    ),
]
ANSWER = (
    "Radau du šaltinius:\n\n"
    f"- Rima Baškienė balsavo už B. [balsavimas]({VOTE}); [projektas]({BILL}).\n"
    f"- Įsigalioja spalio 1 d. ([projektas]({BILL})) Daugiau neradau.\n\n---"
)


def test_an_answer_is_cut_after_its_links_and_at_line_ends():
    found = [(s.text.strip(), s.urls) for s in support.statements(ANSWER)]
    assert [urls for _, urls in found] == [[], [VOTE, BILL], [BILL], []]
    assert found[0][0] == "Radau du šaltinius:"
    assert found[2][0].endswith(f"({BILL}))")
    assert found[3][0] == "Daugiau neradau."


def test_the_checker_sees_whose_votes_and_which_sources():
    text = support.request("Kaip balsavo?", ANSWER, RESULTS)
    assert '[S1]\nRima Baškienė: {"choice": "b"' in text
    assert "voted for motion B" in text
    assert "2. (cites S1, S2) - Rima Baškienė balsavo už B." in text
    assert "1. (cites nothing) Radau du šaltinius:" in text


def test_a_rejection_without_a_reason_is_no_verdict():
    class Checker:
        def with_structured_output(self, *_, **__):
            return self

        def invoke(self, _):
            found = [
                support.Verdict(statement=n, reason="", supported=n != 2)
                for n in range(1, 5)
            ]
            return {"raw": None, "parsed": support.Verdicts(verdicts=found)}

    result = support.check(Checker(), "?", ANSWER, RESULTS)
    assert (result.status, result.unsupported) == ("unchecked", [])


def test_a_rewrite_request_is_known_as_one():
    asked = prompts.unsupported([("Balsavo už.", "Balsavo prieš.")])
    assert "Problem: Balsavo prieš." in asked
    assert prompts.asks_rewrite(asked)
    assert all(prompts.asks_rewrite(text) for text in prompts.RECITE.values())
    assert not prompts.asks_rewrite("Kaip balsavo Rima Baškienė?")


def test_spoiled_copies_change_one_thing_and_keep_every_link():
    people = [("Rima", "Baškienė"), *((f"Vardas{i}", f"Pavardė{i}") for i in range(9))]
    answer = f"2025 m. Rima Baškienė **balsavo už**; buvo 12 balsų. [puslapis]({VOTE})"
    copies = measure.altered(answer, people)
    assert set(copies) == {"number", "speaker", "reversed", "reason"}
    assert "buvo 22 balsų" in copies["number"]
    assert "Vardas6 Pavardė6 **balsavo" in copies["speaker"]
    assert "balsavo prieš" in copies["reversed"]
    assert any(reason in copies["reason"] for reason in measure.REASONS)
    assert all(f"[puslapis]({VOTE})" in text for text in copies.values())
