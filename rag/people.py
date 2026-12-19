"""Find the MP a user means, however the name is written.

Users write surnames in any grammatical case, with or without diacritics, with
or without a given name: "Žemaitaičio", "zemaitaitis", "Remigijus Žemaitaitis".
Every surname part must appear in one of its declined forms; a given name, when
present, narrows the match. When a surname alone fits several MPs, all of them
are returned so the caller can ask which one was meant.

A text that is only a name must not be matched on its surname alone when its
other words are no form of the MP's names: "Artūras Visockas" is not Paulius
Visockas, and "Vaida Alekna" is not Virgilijus Alekna. `other_words` says so.
"""

from __future__ import annotations

from dataclasses import dataclass

from ingest.names import declined_forms, normal


@dataclass(frozen=True)
class Candidate:
    id: int
    full_name: str
    given_name_matched: bool
    # The text has a word that is no form of this MP's surname or given names, nor
    # a given name's initial. Where the text is only a name, it names someone else.
    other_words: bool = False


def rank_mps(words: list[str], people) -> list[Candidate]:
    """people: (id, first_name, last_name, full_name). Folded words as typed."""
    typed = set(words)
    found: list[tuple[str, Candidate]] = []
    for person_id, first, last, full_name in people:
        surname_parts = normal(last).split()
        if not all(typed & declined_forms(part) for part in surname_parts):
            continue
        first_parts = normal(first).split()
        initials = {part[0] for part in first_parts if part}
        given = bool(typed & declined_forms(first))
        if not given and initials:
            # An initial before a surname form (e.g. "A. Gedvilas" -> a + gedvilas)
            surname_forms = declined_forms(surname_parts[0])
            given = any(
                w1 in initials and w2 in surname_forms
                for w1, w2 in zip(words, words[1:], strict=False)
            )
        other = bool(typed - declined_forms(last) - declined_forms(first) - initials)
        found.append((normal(last), Candidate(person_id, full_name, given, other)))
    # Only drop surname-only matches for a surname that already matched a given name,
    # so "Rima Baškienė ir Gedvilas" still returns the ambiguous Gedvilas candidates.
    matched_surnames = {last for last, c in found if c.given_name_matched}
    return [
        c for last, c in found if c.given_name_matched or last not in matched_surnames
    ]


def find_mps(conn, text: str) -> list[Candidate]:
    words = normal(text).split()
    people = conn.execute(
        "SELECT id, first_name, last_name, full_name FROM mps "
        "WHERE name_variants && %s",
        (words,),
    ).fetchall()
    return rank_mps(words, people)
