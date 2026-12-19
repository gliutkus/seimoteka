"""Who submitted each bill on the term-10 agenda, as its own text says.

    uv run python -m ingest.submitters stats   # offline: what the texts say
    uv run python -m ingest.submitters load    # offline: rebuild the two tables

Reads only bill texts already in the cache (ingest.bills harvest) and the people
already loaded. Run `load` again after `ingest.bills load`, which replaces the bill
documents these rows belong to. It can be repeated: each run rebuilds both tables,
bill_submissions and bill_submitters.

After the signature line a bill may say who submits it: "Teikia" (or "Projektą
teikia", "Įstatymą teikia") and then one or more signers. About four documents in
ten do; nothing is concluded about the rest, not even that the Government submitted
them. The forms below were read from all 2,644 texts loaded in December 2026:

    Seimo nariai: A, B, C              members, in lines, numbered or with commas
    Seimo narys (Parašas) A            a member; the capacity may follow "Teikia"
    Seimo Pirmininkas A                an office of the Seimas: Speaker, deputies
    X komiteto vardu / Komiteto pirmininkas A      a committee or commission
    X komiteto pirmininkas A           its chair, who signs for it
    X frakcijos seniūnas A             a parliamentary group
    Respublikos Prezidentas A          another institution

Only the first two are a member's own sponsorship. A revision has a text and signers
of its own: XVP-9(2) signed for a committee says who revised it, not who initiated
XVP-9, so rows belong to a document, never to a project as a whole.

A person is an MP only when the whole printed name is the roster's, diacritics and
dashes aside. Every other name ("Dalia Asanavičiūtė", a misprint, a member of an
earlier term) is kept as printed with no MP. Reading stops at the first line that is
none of these forms, such as an annex.
"""

from __future__ import annotations

import argparse
import re
from collections import Counter
from dataclasses import dataclass, field

import psycopg

from .bills import body
from .config import DATABASE_URL, TERM_ID
from .db import ensure_schema
from .http import fetch
from .names import FORMER_NAMES, normal
from .stenograms import text_url

CUE = re.compile(r"^(?:(?:Įstatymą|Projektą) )?teikia\b[\s:]*(?P<rest>.*)$", re.I)
# Blanks of the signature form, at times left unclosed: "(Parašas Juozas Olekas".
FORM = re.compile(r"\(\s*(?:Pareigos|Parašas|Vardas ir pavardė)\s*\)?", re.I)
WITHDRAWN = re.compile(r"\s*\(atsiėmė parašą [\d-]+\)")
NUMBERING = re.compile(r"^\d+\s*[.)]\s*")
ANNEX = re.compile(r"^Lietuvos Respublikos$|priedas$", re.I)
WORDS = r"(?:[^\W\d_]+,? ){1,8}?"  # the name of a committee
CHAIR = r"pirminink(?:as|ė|o pavaduotoj(?:as|a))"
# (capacity, whether it covers every name after it, how it is printed)
ROLES = [
    (capacity, many, re.compile(rf"^(?:{pattern})(?![\w-])[\s:,]*", re.I))
    for capacity, many, pattern in (
        ("member", True, r"(?:LR )?Seimo nariai"),
        ("member", False, r"(?:LR )?Seimo nar(?:ys|ė)"),
        ("member", True, rf"(?:Seimo )?{WORDS}komiteto nariai"),
        (
            "office",
            False,
            r"Seimo (?:pirminink(?:as|ė)|vicepirminink(?:as|ė)"
            r"|pirmininko (?:pirm(?:asis|oji) )?pavaduotoj(?:as|aa?))",
        ),
        ("body", False, rf"(?:{WORDS})?(?:komiteto|komisijos) vardu"),
        ("body", False, rf"(?:{WORDS})?(?:komiteto|komisijos) {CHAIR}"),
        ("body", False, rf"{WORDS}komitetas"),
        ("body", False, r"[^\W\d_]+(?:-[^\W\d_]+)? frakcijos seniūn(?:as|ė)"),
        ("body", False, r"Respublikos Prezident(?:as|ė)"),
        ("body", False, r"Ministr(?:as|ė) Pirminink(?:as|ė)"),
        ("body", False, r"Lietuvos Aukščiausiojo Teismo pirminink(?:as|ė)"),
    )
]
# A person's name as signers print it; a stray letter beside it is a misprint.
NAME = re.compile(
    r"^(?:\w )?(?!Seimo )[^\W\d_a-ząčęėįšųūž][^\W\d_]*[a-ząčęėįšųūž]"
    r"(?:(?:\s+|\s*[-–]\s*)[^\W\d_a-ząčęėįšųūž][^\W\d_]*[a-ząčęėįšųūž]){1,3}(?: \w)?$"
)


@dataclass(frozen=True)
class Signer:
    printed: str  # the name; "" when only a body is named
    capacity: str  # member | office | body
    role: str | None  # as printed; None when the text gives a name alone
    mp_id: int | None
    withdrawn: bool = False


@dataclass
class Submission:
    """What one bill text says. `statement`: named, blank (a "Teikia" with no
    readable signer after it) or none (no such line). A blank often still says in
    what capacity it was submitted ("Seimo nariai", and no names): `role`."""

    statement: str
    role: str | None = None
    signers: list[Signer] = field(default_factory=list)
    stopped_at: str | None = None  # the line reading ended at, for `stats`


def roster_names(people) -> dict[str, int | None]:
    """Folded full name, and a former one, -> MP id; None where two MPs share it."""
    names: dict[str, int | None] = {}
    for mp_id, full_name in people:
        for name in (full_name, " ".join(FORMER_NAMES.get(mp_id, ()))):
            if key := normal(name):
                names[key] = None if key in names else mp_id
    return names


def tidy(line: str) -> str:
    return " ".join(FORM.sub(" ", line).split()).strip(" ,;")


def split_names(text: str, names: dict) -> list[str] | None:
    """The names in a line: one per comma, or roster names printed side by side.
    None when something in it is not a name."""
    out: list[str] = []
    for part in re.split(r"[,;]", text):
        part = NUMBERING.sub("", part.strip())
        if not part:
            continue
        bare = WITHDRAWN.sub("", part)
        words = bare.split()
        run = roster_run(words, names) if normal(bare) not in names else None
        if run:
            out += run
        elif normal(bare) in names or NAME.match(bare):
            out.append(part)
        else:
            return None
    return out


def roster_run(words: list[str], names: dict) -> list[str] | None:
    """Words that are nothing but roster names one after another, as those names."""
    if not words:
        return []
    for size in range(2, min(5, len(words)) + 1):
        name = " ".join(words[:size])
        if normal(name) in names:
            rest = roster_run(words[size:], names)
            if rest is not None:
                return [name, *rest]
    return None


def read_role(line: str) -> tuple[str, bool, str, str] | None:
    """(capacity, covers many, role as printed, what follows it)."""
    for capacity, many, pattern in ROLES:
        if match := pattern.match(line):
            return capacity, many, match[0].strip(" :,"), line[match.end() :].strip()
    return None


def read(texts: list[str], names: dict[str, int | None]) -> Submission:
    """The submitters a bill's paragraphs name; see the module notes."""
    start = next(
        (k for k, text in enumerate(texts) if is_cue(text, names)),
        None,
    )
    if start is None:
        return Submission("none")
    lines = [CUE.match(texts[start])["rest"], *texts[start + 1 :]]
    found = Submission("blank")
    capacity, many, role, behalf = "member", True, None, None
    waiting = False  # a body was named and no person has signed for it yet
    k = 0

    def close_body() -> None:
        if waiting:
            found.signers.append(Signer("", "body", role, None))

    while k < len(lines):
        line = tidy(lines[k])
        k += 1
        if not line:
            continue
        if ANNEX.search(line):
            found.stopped_at = line
            break
        parsed = read_role(line)
        people = split_names(parsed[3] if parsed else line, names)
        if people is None or (not parsed and not people):
            following = tidy(lines[k]) if k < len(lines) else ""
            joined = f"{line} {following}"
            if following[:1].islower() and read_role(joined):
                lines[k] = joined  # a role broken over two lines
                continue
            found.stopped_at = line
            break
        if parsed:
            kind, many, printed_role, _ = parsed
            # "X komiteto vardu", then "Komiteto pirmininkas A": one signature
            if kind == "body" and waiting and behalf:
                role = f"{behalf}, {printed_role}"
            else:
                close_body()
                role = printed_role
            capacity = kind
            behalf = printed_role if printed_role.lower().endswith("vardu") else None
            waiting = kind == "body"
        for name in people:
            printed = WITHDRAWN.sub("", name)
            found.signers.append(
                Signer(
                    printed,
                    capacity,
                    role,
                    names.get(normal(printed)),
                    withdrawn=printed != name,
                )
            )
            waiting = False
            if not many:  # the capacity was that one person's
                capacity, many, role, behalf = "member", True, None, None
    close_body()
    if found.signers:
        found.statement = "named"
    else:
        found.role = role
    return found


def is_cue(text: str, names: dict) -> bool:
    """Whether a paragraph opens the submitter statement. "Teikia" also starts
    sentences of law ("teikia savo sprendimą ..."), so what follows it on the line
    must itself be a signer."""
    match = CUE.match(text)
    if not match:
        return False
    rest = tidy(match["rest"])
    if not rest:
        return True
    parsed = read_role(rest)
    if parsed:
        return split_names(parsed[3], names) is not None
    return bool(re.search(r"(?:pirminink(?:as|ė)|savivaldybių)$", rest)) or bool(
        split_names(rest, names)
    )


def read_document(document: str, names: dict[str, int | None]) -> Submission:
    return read([p.text for p in body(document)], names)


# ------------------------------------------------------------ stats, load


def submissions(conn):
    """(document id, bill number, submission or None when not cached)."""
    names = roster_names(conn.execute("SELECT id, full_name FROM mps").fetchall())
    rows = conn.execute(
        "SELECT id, metadata->>'bill_number', source_url FROM documents "
        "WHERE doc_type = 'bill' AND term_id = %s ORDER BY id",
        (TERM_ID,),
    ).fetchall()
    for document_id, bill, url in rows:
        document = fetch(text_url(url), suffix=".html", offline=True)
        read_ = None if document is None else read_document(document, names)
        yield document_id, bill, read_


def stats(args: argparse.Namespace) -> None:
    counts, unmatched, stops = Counter(), Counter(), Counter()
    with psycopg.connect(DATABASE_URL) as conn:
        conn.read_only = True
        for _, _, found in submissions(conn):
            counts["documents"] += 1
            if found is None:
                counts["documents not cached"] += 1
                continue
            counts[f"statement: {found.statement}"] += 1
            if found.role:
                counts[f"blank, after: {found.role}"] += 1
            stops[found.stopped_at] += found.stopped_at is not None
            for capacity in {s.capacity for s in found.signers}:
                counts[f"documents signed as: {capacity}"] += 1
            for s in found.signers:
                counts[f"signatures as: {s.capacity}"] += 1
                counts["signatures withdrawn"] += s.withdrawn
                if not s.printed:
                    counts["signatures: body only, no person"] += 1
                elif s.mp_id:
                    counts["signatures: matched to one MP"] += 1
                else:
                    counts["signatures: name not matched"] += 1
                    unmatched[f"{s.printed} [{s.capacity}]"] += 1
    for key, value in sorted(counts.items()):
        print(f"  {value:>7,}  {key}")
    print("  names not matched:", dict(unmatched.most_common()))
    print("  reading ended at:", dict(stops.most_common()))


def load(args: argparse.Namespace) -> None:
    ensure_schema()
    counts, texts, signers = Counter(), [], []
    with psycopg.connect(DATABASE_URL) as conn, conn.cursor() as cur:
        for document_id, _, found in submissions(conn):
            if found is None:
                counts["documents not cached"] += 1
                continue
            texts.append((document_id, found.statement, found.role))
            counts[f"statement: {found.statement}"] += 1
            for n, s in enumerate(found.signers, 1):
                signers.append(
                    (document_id, n, s.printed or None, s.role, s.capacity)
                    + (s.mp_id, s.withdrawn)
                )
        if not texts:
            raise SystemExit("no bill text is cached; the tables were left as they are")
        cur.execute("TRUNCATE bill_submitters, bill_submissions")
        with cur.copy(
            "COPY bill_submissions (document_id, statement, unnamed_role) FROM STDIN"
        ) as copy:
            for row in texts:
                copy.write_row(row)
        with cur.copy(
            "COPY bill_submitters (document_id, ordinal, printed, role, capacity, "
            "mp_id, withdrawn) FROM STDIN"
        ) as copy:
            for row in signers:
                copy.write_row(row)
    counts["signatures"] = len(signers)
    for key, value in sorted(counts.items()):
        print(f"  {value:>7,}  {key}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("stats", help="report what the texts say").set_defaults(func=stats)
    sub.add_parser("load", help="rebuild both tables").set_defaults(func=load)
    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
