"""Find the MP a user means, however the name is written.

Users write surnames in any grammatical case, with or without diacritics, with
or without a given name: "Žemaitaičio", "zemaitaitis", "Remigijus Žemaitaitis".
Every surname part must appear in one of its declined forms; a given name, when
present, narrows the match. When a surname alone fits several MPs, all of them
are returned so the caller can ask which one was meant.

A question can name several people, so each surname is resolved by itself: only a
given name beside it decides it. In "Rima Baškienė ir Gedvilas" either Gedvilas may
be meant, and so in "Martynas Katelynas ir Gedvilas", though one is a Martynas.

A text that is only a name must not be matched on its surname alone when its
other words are no form of the MP's names: "Artūras Visockas" is not Paulius
Visockas, and "Vaida Alekna" is not Virgilijus Alekna. `other_words` says so.
"""

from __future__ import annotations

from dataclasses import dataclass

from ingest.names import FORMER_NAMES, declined_forms, normal


@dataclass(frozen=True)
class Candidate:
    id: int
    full_name: str
    given_name_matched: bool
    # The text has a word that is no form of this MP's surname or given names, nor
    # a given name's initial. Where the text is only a name, it names someone else.
    other_words: bool = False


# One-letter words that can stand before a surname without being an initial:
# "o" ("and", "but") and "į" ("to"), folded.
NOT_INITIALS = frozenset({"o", "i"})


def given_beside(words: list[str], person, surnames: frozenset[str]) -> bool:
    """Whether a given name of this person stands beside their surname in the text,
    before it or after it, with nothing between but their other names and initials.
    An initial right before the surname counts too: "A. Gedvilas".
    `surnames`: the surname forms of everyone the text may name. A given name right
    before another person's surname is that person's: "Gedvilas, Martynas Katelynas"."""
    _, first, last, _ = person
    family, given = declined_forms(last), declined_forms(first)
    initials = {part[0] for part in normal(first).split()}
    own = family | given | initials
    for at, word in enumerate(words):
        if word not in family:
            continue
        if at and words[at - 1] in initials - NOT_INITIALS:
            return True
        for step in (-1, 1):
            i = at + step
            while 0 <= i < len(words) and words[i] in own:
                following = words[i + 1] if i + 1 < len(words) else ""
                others = step > 0 and following in surnames - family
                if words[i] in given and not others:
                    return True
                i += step
    return False


def rank_mps(words: list[str], people) -> list[Candidate]:
    """people: (id, first_name, last_name, full_name). Folded words as typed, in
    their order."""
    typed = set(words)
    named = [
        person
        for person in people
        if all(typed & declined_forms(part) for part in normal(person[2]).split())
    ]
    surnames = frozenset().union(*(declined_forms(last) for _, _, last, _ in named))
    found, decided = [], set()
    for person in named:
        person_id, first, last, full_name = person
        given = given_beside(words, person, surnames)
        initials = {part[0] for part in normal(first).split()}
        other = bool(typed - declined_forms(last) - declined_forms(first) - initials)
        found.append((Candidate(person_id, full_name, given, other), last))
        if given:
            decided |= typed & declined_forms(last)
    # A surname that a given name decided is nobody else's.
    return [
        candidate
        for candidate, last in found
        if candidate.given_name_matched or typed & declined_forms(last) - decided
    ]


def find_mps(conn, text: str) -> list[Candidate]:
    words = normal(text).split()
    people = conn.execute(
        "SELECT id, first_name, last_name, full_name FROM mps"
    ).fetchall()
    # A former name finds the same MP, who is shown by the name of today.
    people += [
        (person_id, *FORMER_NAMES[person_id], full_name)
        for person_id, _, _, full_name in people
        if person_id in FORMER_NAMES
    ]
    best: dict[int, Candidate] = {}
    for found in rank_mps(words, people):
        known = best.get(found.id)
        if known is None or (found.given_name_matched, not found.other_words) > (
            known.given_name_matched,
            not known.other_words,
        ):
            best[found.id] = found
    return list(best.values())
