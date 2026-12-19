"""Explanatory notes (aiškinamasis raštas) of the bills on the term-10 agenda.

    uv run python -m ingest.notes harvest   # network; shares the Seimas lock
    uv run python -m ingest.notes stats     # offline: parsing report
    uv run python -m ingest.notes load      # offline: documents + chunks

A note is where whoever submits a bill says why. e-seimas keeps it as a document of
its own (TAK), and the bill's page names it only after a script has run. The public
document search (ingest.eseimas) lists notes by type and date, each registered under
the number of the bill version it explains: XVP-1521(2) has its own note, beside that
of XVP-1521. `harvest` lists them, keeps those of bills that were on the agenda in
any version, and fetches their texts. A registered note has its own link, so a cached
text is never fetched again. A note keeps its own number: one written for XVP-238 is
never presented as that of XVP-238(2), which may say something else.

Which version a note explains is the number it is registered under, not its title:
XIVP-1050(3)'s is titled as that of XIVP-2050(3), by mistake, and is about the former.

The list also has notes of ministers' orders and council decisions; they are left
out by their numbers. A note that covers several bills is registered once under each;
one text registered on one day is stored once, with the numbers of all its bills.

Notes answer the questions the Seimas Statute lists (why the bill, by whom, what is
in force now, what changes, at what cost ...), as numbered headings, usually 16 and
usually bold. Authors reword, misnumber and unbold them, and number lists inside an
answer too. So headings are the bold numbered paragraphs whose numbers go up, then
numbered paragraphs that fill a gap between two of those. A heading numbered like the
one before it counts when the number it should have had is missing. What follows the
last answer is who submits the bill ("Teikia") and the footnotes. A table row is read
as one line, its cells parted by " | ". Pictures are not read.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import re
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import psycopg
from lxml import html as LH
from psycopg.types.json import Jsonb

from .bills import CHUNK_COLUMNS, LOCK, SUBMITTED, TEXT, Section, chunks_of
from .config import DATA_DIR, DATABASE_URL, TERM_ID
from .db import ensure_schema
from .eseimas import PAGE_ROWS, ROW_COUNT, SITE, Search, SearchChanged
from .http import _cache_path, fetch
from .seimas import VILNIUS
from .stenograms import text_url
from .text import clean, join_superscripts

DOC_TYPE = "explanatory_note"
KIND = "Aiškinamasis raštas"  # the document type, as the search form names it
LISTING = DATA_DIR / "seimas_notes_listed.json"
STATUS = DATA_DIR / "seimas_notes.json"
FIRST_DAY = date(2020, 11, 13)  # the term-9 Seimas, whose bills this one still votes on
WINDOW = timedelta(days=90)  # listed by one search
MAX_OTHER = 0.02  # share of a search's results that may be of another type
BASE = re.compile(r"^[XIV]+P-\d+")  # XVP-238 of XVP-238(2)
NUMBERED = re.compile(
    r"^(\d{1,2})\.\s*(?=[^\d\s])"
)  # "3. Kaip", not "3.1." or "3 Kaip"
NOTE_TITLE = re.compile(r"AIŠKINAMASIS\s+RAŠTAS", re.IGNORECASE)
FOOTNOTE = re.compile(r"^\[\d+\]")
FOOTNOTES = "Išnašos"
SHORT_ANSWERS = "Trumpi atsakymai"
SHORT_CHARS = 80  # an answer no longer than this is grouped with the others
SIGNED_CHARS = 60  # "Teikia Seimo nariai:" is a short line of its own
LINES = ("p", "h1", "h2", "h3", "h4", "h5", "h6")


def base(number: str) -> str | None:
    """A bill's number without its version; None for the note of something that is
    not a bill before the Seimas, such as a minister's order or a council decision."""
    match = BASE.match(number)
    return match[0] if match else None


# ------------------------------------------------------------------ listing


def read_rows(results: str) -> list[dict]:
    """The documents in one answer of the search, each with its type."""
    found = []
    for row in LH.fromstring(f"<div>{results}</div>").xpath(".//tr[@data-rk]"):
        cells = row.findall("td")
        texts = [" ".join(td.text_content().split()) for td in cells]
        guid, links = row.get("data-rk"), row.findall(".//a")
        if (
            len(cells) != 7
            or len(links) != 1
            or not re.fullmatch(r"\d{4}-\d\d-\d\d", texts[5])
            or not re.fullmatch(r"[0-9a-f]{32}", guid)
        ):
            raise SearchChanged(f"a result reads differently: {' | '.join(texts)}")
        title = " ".join(links[0].text_content().split())
        found.append(
            {
                "kind": texts[2],
                "url": f"{SITE}/portal/legalAct/lt/TAK/{guid}",
                "bill": texts[4],
                "registered": texts[5],
                "title": title,
                "submitted_by": texts[3].rpartition("Parengė:")[2].strip(),
            }
        )
    return found


def list_window(search: Search, start: date, end: date) -> list[dict]:
    """Every note registered from `start` to `end`, both included. The portal files a
    rare document of another type among the notes: those are named and left out, and
    more than a few of them mean that the search lost its type filter."""
    results = search.submit(start, end)
    total = ROW_COUNT.search(results)
    if not total:
        raise SearchChanged("the results table is missing")
    total, rows = int(total[1]), read_rows(results)
    if len(rows) < total:
        rows = []
        for first in range(0, total, PAGE_ROWS):
            rows += read_rows(search.page(first))
    if len({r["url"] for r in rows}) != total:
        raise SearchChanged(f"{total} notes from {start} to {end}, {len(rows)} read")
    other = [r for r in rows if r["kind"] != KIND]
    if len(other) > max(1, total * MAX_OTHER):
        raise SearchChanged(f"{len(other)} of {total} results are not notes")
    for r in other:
        print(f"left out, {r['kind']}: {r['url']}", flush=True)
    return [
        {k: v for k, v in r.items() if k != "kind"} for r in rows if r["kind"] == KIND
    ]


def listed() -> list[dict]:
    """The notes listed so far, oldest first."""
    return json.loads(LISTING.read_text("utf-8")) if LISTING.exists() else []


def agenda_bills(conn) -> dict[str, list[tuple]]:
    """Bill number -> (document, title) of each bill document on the agenda. Five
    numbers have two documents."""
    bills: dict[str, list[tuple]] = {}
    for number, url, title in conn.execute(
        "SELECT DISTINCT ON (document_url) bill_number, document_url, title "
        "FROM agenda_items WHERE document_url IS NOT NULL AND bill_number IS NOT NULL "
        "ORDER BY document_url, id DESC"
    ):
        bills.setdefault(number, []).append((url, title))
    return bills


def of_agenda(notes: list[dict], bills) -> list[dict]:
    """The notes of bills that were on the agenda in any version."""
    bases = {base(number) for number in bills} - {None}
    return [n for n in notes if base(n["bill"]) in bases]


def spread(items: list, limit: int | None) -> list:
    """At most `limit` items, evenly spaced over the list."""
    if limit is None or len(items) <= limit:
        return items
    return [items[k * len(items) // limit] for k in range(limit)]


# ------------------------------------------------------------------ parsing


@dataclass(frozen=True)
class Line:
    text: str
    bold: bool  # whether any of it is set in bold


def lines(document: str) -> list[Line]:
    """The text in order: paragraphs, headings, and table rows as one line each."""
    root = LH.fromstring(document)
    join_superscripts(root)
    out = []

    def read(element) -> None:
        for child in element.iterchildren("*"):
            if child.tag in LINES:
                text = clean(child.text_content())
                if re.search(r"[^\W_]", text):  # a bare rule ("____") is no text
                    bold = any(
                        clean(b.text_content()) for b in child.iter("b", "strong")
                    )
                    out.append(Line(text, bold or child.tag != "p"))
            elif child.tag == "tr":
                cells = [td for td in child.iterchildren("td", "th")]
                texts = [clean(" ".join(td.itertext())) for td in cells]
                if sum(map(bool, texts)) > 1 and not child.findall(".//table"):
                    out.append(Line(" | ".join(texts), False))
                else:
                    read(child)
            elif child.tag not in ("script", "style", "head"):
                read(child)

    read(root)
    return out


def heading_places(texts: list[Line]) -> dict[int, int]:
    """Where the note's own headings are: line -> printed number."""
    numbered = [
        (at, int(match[1]), line.bold)
        for at, line in enumerate(texts)
        if (match := NUMBERED.match(line.text))
    ]
    strong = [(at, n) for at, n, bold in numbered if bold]
    weak = [(at, n) for at, n, bold in numbered if not bold]
    chosen: list[tuple[int, int]] = []
    last = 0
    for k, (at, n) in enumerate(strong):
        repeated = n == last and k + 1 < len(strong) and strong[k + 1][1] == last + 2
        if n > last or repeated:
            chosen.append((at, n))
            last = last + 1 if repeated else n
    places = dict(chosen)
    # Gaps, read backwards: a list inside an answer comes before the next heading.
    ends = [(-1, 0), *chosen]
    for (start, low), (end, high) in zip(ends, ends[1:], strict=False):
        before = end
        for n in range(high - 1, low, -1):
            fits = [at for at, m in weak if m == n and start < at < before]
            if fits:
                before = fits[-1]
                places[before] = n
    after, last = chosen[-1] if chosen else (-1, 0)
    for at, n in weak:
        if at > after and n == last + 1:
            places[at] = last = n
    return dict(sorted(places.items()))


def parse(document: str) -> list[Section]:
    """A note's sections in order: its answers under their own headings, who submits
    the bill, footnotes. A note without numbered headings is one section of text."""
    texts = lines(document)
    places = heading_places(texts)
    sections: list[Section] = []
    if not places:
        title = next((k for k, t in enumerate(texts) if NOTE_TITLE.search(t.text)), -1)
        sections.append(Section(TEXT))
        texts = texts[title + 1 :]
    last = max(places, default=-1)
    for at, line in enumerate(texts):
        text = line.text
        if at in places:
            sections.append(Section(text))
        elif FOOTNOTE.match(text) and at > last:
            if sections[-1].heading != FOOTNOTES:
                sections.append(Section(FOOTNOTES))
            sections[-1].paragraphs.append(text)
        elif (
            at > last
            and re.match(rf"{SUBMITTED}\b", text)
            and len(text) <= SIGNED_CHARS
        ):
            rest = text[len(SUBMITTED) :].strip(" :")
            sections.append(Section(SUBMITTED, [rest] if rest else []))
        elif sections:  # what precedes the first heading is the title
            sections[-1].paragraphs.append(text)
    return [s for s in sections if s.paragraphs or s.heading not in (TEXT, SUBMITTED)]


def grouped(sections: list[Section]) -> list[Section]:
    """The sections to search: a note's short answers ("Nėra.", "Negauta.") are put
    together in one section, each after its question, and questions left without an
    answer are dropped. Alone, a one-line answer is mostly its question, the same in
    every note, and takes the place of a passage that says something."""
    long, short = [], []
    for section in sections:
        answer = " ".join(section.paragraphs).strip()
        if len(answer) > SHORT_CHARS:
            long.append(section)
        elif answer:
            short.append(f"{section.heading} {answer}")
    return [*long, *([Section(SHORT_ANSWERS, short)] if short else [])]


# ------------------------------------------------------------------ harvest


def readable(body: str) -> bool:
    """Whether a page is a document with text, not an error served with status 200."""
    return any(
        NOTE_TITLE.search(line.text) or NUMBERED.match(line.text)
        for line in lines(body)
    )


def harvest(args: argparse.Namespace) -> None:
    lock = LOCK.open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise SystemExit("another Seimas harvest is running; one at a time") from exc
    until = args.until or datetime.now(VILNIUS).date()
    known = {n["url"]: n for n in listed()}
    search, start = Search(KIND), args.since
    while start <= until:
        end = min(start + WINDOW, until)
        rows = list_window(search, start, end)
        known |= {r["url"]: r for r in rows}
        notes = sorted(known.values(), key=lambda n: (n["registered"], n["url"]))
        LISTING.write_text(json.dumps(notes, ensure_ascii=False, indent=1), "utf-8")
        print(f"{start} to {end}: {len(rows)} notes", flush=True)
        start = end + timedelta(days=1)
    with psycopg.connect(DATABASE_URL) as conn:
        wanted = of_agenda(listed(), agenda_bills(conn))
    if args.limit is not None:  # a sample of this period; otherwise all still missing
        span = (args.since.isoformat(), until.isoformat())
        wanted = [n for n in wanted if span[0] <= n["registered"] <= span[1]]
        wanted = spread(wanted, args.limit)
    made, failed, started = 0, [], time.monotonic()
    for n, note in enumerate(wanted, 1):
        target = text_url(note["url"])
        if not _cache_path(target, ".html").exists():
            made += 1
            if fetch(target, suffix=".html", timeout=60, valid=readable) is None:
                failed.append(target)
        if n % 50 == 0 or n == len(wanted):
            state = {
                "note": n,
                "of": len(wanted),
                "requests": made,
                "failed": len(failed),
                "elapsed_min": round((time.monotonic() - started) / 60, 1),
                "failed_urls": failed[:20],
            }
            STATUS.write_text(json.dumps(state, indent=2), "utf-8")
            print(json.dumps(state), flush=True)


# ------------------------------------------------------------ stats, load


def cached(note: dict) -> str | None:
    return fetch(text_url(note["url"]), suffix=".html", offline=True, valid=readable)


def stats(args: argparse.Namespace) -> None:
    counts, lengths, irregular = Counter(), [], []
    with psycopg.connect(DATABASE_URL) as conn:
        bills = agenda_bills(conn)
    notes = of_agenda(listed(), bills)
    for note in notes:
        document = cached(note)
        if document is None:
            counts["notes not cached"] += 1
            continue
        counts["notes"] += 1
        counts["notes of a version on the agenda"] += note["bill"] in bills
        texts = lines(document)
        numbers = list(heading_places(texts).values())
        if numbers != list(range(1, 17)):
            irregular.append((note["bill"], numbers))
        sections = parse(document)
        counts["sections"] += len(sections)
        counts["sections without text"] += sum(not s.paragraphs for s in sections)
        pieces = chunks_of(grouped(sections), note_title(note, bills), note["bill"])
        lengths += [len(text) for _, text in pieces]
    counts["chunks"] = len(lengths)
    counts["notes not headed 1 to 16"] = len(irregular)
    counts["agenda bill versions without a listed note"] = len(
        set(bills) - {n["bill"] for n in notes}
    )
    for key, value in sorted(counts.items()):
        print(f"  {value:>7,}  {key}")
    if lengths:
        print(
            f"  chunk length: mean {sum(lengths) // len(lengths)}, max {max(lengths)}"
        )
    for bill, numbers in irregular[:30]:
        print(f"  {bill}: {numbers}")


def note_title(note: dict, bills: dict[str, list[tuple]]) -> str:
    """Titled by the bill, whose name the agenda gives: a note of several bills is
    registered as "... dėl įstatymų projektų Reg. Nr. ...", without their names."""
    if note["bill"] in bills:
        return f"{KIND}: {bills[note['bill']][0][1]}"
    return note["title"]


def shared(texts: list[tuple[dict, list[Section]]], bills) -> list[tuple]:
    """(note, its sections, the bills it is filed for) for each different note. The
    same text filed under several bills on one day is one note, shown as that of the
    first of them that was on the agenda."""
    groups: dict[tuple, list[tuple]] = {}
    for note, sections in texts:
        text = tuple((s.heading, *s.paragraphs) for s in sections)
        groups.setdefault((note["registered"], text), []).append((note, sections))
    found = []
    for copies in groups.values():
        lead = next((c for c in copies if c[0]["bill"] in bills), copies[0])
        found.append((*lead, list(dict.fromkeys(n["bill"] for n, _ in copies))))
    return found


def load(args: argparse.Namespace) -> None:
    ensure_schema()
    counts, rows = Counter(), []
    with psycopg.connect(DATABASE_URL) as conn, conn.cursor() as cur:
        embedded = cur.execute(
            "SELECT count(*) FROM chunks WHERE doc_type = %s AND embedding IS NOT NULL",
            (DOC_TYPE,),
        ).fetchone()[0]
        if embedded and not args.force:
            raise SystemExit(
                f"{embedded} note chunks carry embeddings; "
                "--force rebuilds and drops them"
            )
        bills = agenda_bills(conn)
        cur.execute("DELETE FROM documents WHERE doc_type = %s", (DOC_TYPE,))
        texts = []
        for note in of_agenda(listed(), bills):
            document = cached(note)
            if document is None:
                counts["notes not cached"] += 1
                continue
            counts["notes"] += 1
            texts.append((note, grouped(parse(document))))
        for note, sections, numbers in shared(texts, bills):
            title = note_title(note, bills)
            metadata = {
                "bill_number": note["bill"],
                "bills": numbers,  # every bill this text is filed for
                # the documents of exactly this version; none if it was not considered
                "bill_urls": [url for url, _ in bills.get(note["bill"], [])],
                "registered_title": note["title"],
                "submitted_by": note["submitted_by"],
                "text_url": text_url(note["url"]),
            }
            doc_id = cur.execute(
                "INSERT INTO documents "
                "(doc_type, title, doc_date, term_id, source_url, metadata) "
                "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                (
                    DOC_TYPE,
                    title,
                    note["registered"],
                    TERM_ID,
                    note["url"],
                    Jsonb(metadata),
                ),
            ).fetchone()[0]
            counts["different notes"] += 1
            counts["of a version on the agenda"] += note["bill"] in bills
            pieces = chunks_of(sections, title, note["bill"])
            for ordinal, (heading, text) in enumerate(pieces):
                rows.append(
                    (
                        doc_id,
                        ordinal,
                        text,
                        DOC_TYPE,
                        note["registered"],
                        note["url"],
                        heading,
                        note["bill"],
                    )
                )
        with cur.copy(f"COPY chunks ({CHUNK_COLUMNS}) FROM STDIN") as copy:
            for row in rows:
                copy.write_row(row)
    counts["chunks"] = len(rows)
    for key, value in counts.items():
        print(f"  {value:>7,}  {key}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("harvest", help="list and fetch notes (network)")
    p.add_argument(
        "--since",
        type=date.fromisoformat,
        default=FIRST_DAY,
        help="list notes registered from this day; also continues a stopped listing",
    )
    p.add_argument("--until", type=date.fromisoformat, help="default: today")
    p.add_argument(
        "--limit", type=int, help="a sample: this many notes, evenly over the period"
    )
    p.set_defaults(func=harvest)
    sub.add_parser("stats", help="parse cached notes and report").set_defaults(
        func=stats
    )
    p = sub.add_parser("load", help="rebuild note documents and chunks")
    p.add_argument(
        "--force", action="store_true", help="rebuild even if chunks are embedded"
    )
    p.set_defaults(func=load)
    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
