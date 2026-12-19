"""New plenary stenograms from the public document search of e-seimas.lrs.lt.

    uv run python -m ingest.eseimas harvest   # list and download new stenograms
    uv run python -m ingest.eseimas check     # does it still work? (no database)

The list of stenograms came from lrs.lt, which refuses automated requests since
September 2026. e-seimas, where the texts are, still answers, and its search form
(https://e-seimas.lrs.lt/portal/documentSearch/lt) finds documents by type and
date. It is a page for people, not a service: it has no documented interface, so

- fields are found by their names and labels, and anything unexpected raises
  SearchChanged instead of reading as "no new stenograms";
- a refusal (http.Blocked) stops the run. It is not worked around;
- one answer is about 4 MB, so requests are few and at least PAUSE apart;
- `check` searches for sittings known to be there, and compares the list with the
  sittings in which data.gov.lt records votes. It runs daily on
  the owner's Mac (deploy/stenograms_check.sh), as e-seimas refuses GitHub's servers;
  GitHub then emails the owner about a problem.

`harvest` writes the stenograms it found to stenograms.LISTING; their number, date
and kind come from the heading of the official text, not from the search.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from lxml import etree
from lxml import html as LH

from . import portal, stenograms
from .http import Blocked, fetch, send
from .seimas import VILNIUS
from .text import SAFE_XML

SITE = "https://e-seimas.lrs.lt"
SEARCH = f"{SITE}/portal/documentSearch/lt"
KIND = "Stenograma"  # the document type, as the form's list names it
PAUSE = 4.0  # seconds between requests to the search
PAGE_ROWS = 50  # the most rows the results table offers to show at once
WINDOW = timedelta(days=28)  # searched at once; halved when the results do not fit
OVERLAP = timedelta(days=30)  # searched again behind the newest sitting known
LATE = timedelta(days=7)  # a stenogram missing longer than this is a problem
LOOK_BACK = timedelta(days=60)  # what `check` compares
# A search with a known answer: it tells "nothing new" from "nothing works".
KNOWN = (date(2026, 9, 15), date(2026, 9, 17), {178, 179, 180, 181})
ROW_COUNT = re.compile(r"rowCount:(\d+)")
MONTHS = (
    "sausio vasario kovo balandžio gegužės birželio liepos rugpjūčio rugsėjo spalio "
    "lapkričio gruodžio"
).split()
HEADING = re.compile(
    r"(?P<kind>\w+)\s+posėdžio\s+NR\.\s*(?P<number>\d+)\s+STENOGRAMA\s+"
    r"(?P<year>\d{4})\s*m\.\s*(?P<month>\w+)\s+(?P<day>\d{1,2})(?:[–-]\d{1,2})?\s*d\.",
    re.IGNORECASE,
)
KINDS = {
    "rytinio": "Rytinis posėdis",
    "vakarinio": "Vakarinis posėdis",
    "nenumatyto": "Nenumatytas posėdis",
}


class SearchChanged(Exception):
    """The search page no longer looks the way this module reads it."""


class NoAnswer(Exception):
    """The site did not answer, or answered with an error."""


@dataclass(frozen=True)
class Found:
    number: int
    registered: date
    url: str


# ------------------------------------------------------------------- search


class Search:
    """One visit to the search form: the page, the document type, then searches."""

    def __init__(self, kind: str = KIND) -> None:
        self.session = requests.Session()
        try:
            page = LH.fromstring(self._ask("GET", SEARCH))
        except etree.ParserError as exc:
            raise SearchChanged("the search page was empty or unreadable") from exc
        forms = [f for f in page.forms if (f.get("id") or "").endswith(":contentForm")]
        if len(forms) != 1:
            raise SearchChanged("the search form is not on the page")
        form = forms[0]
        self.form = form.get("id")
        action = form.get("action") or ""
        self.url = urljoin(SEARCH, action)
        if urlparse(self.url).hostname != urlparse(SITE).hostname:
            raise SearchChanged(f"unexpected form action host: {self.url!r}")
        self.fields = {k: v or "" for k, v in form.form_values()}
        names = [e.get("name") for e in form.iter("input", "select") if e.get("name")]
        self.kind = self._one(names, "sortDropdown_input")
        dates = [n for n in names if n.endswith(":calendar_input")]
        dates = [n for n in dates if ":adoptionDateInterval:" in n]
        if len(dates) != 2 or "DateFrom" not in dates[0]:
            raise SearchChanged("the two date fields are not on the form")
        self.since, self.until = dates
        self.button = f"{self.form}:searchParamPane:searchButton"
        if not form.xpath(".//button[@name=$name]", name=self.button):
            raise SearchChanged("the search button is not on the form")
        values = [
            option.get("value")
            for option in form.xpath(".//select[@name=$name]/option", name=self.kind)
            if option.text_content().strip() == kind
        ]
        if len(values) != 1:
            raise SearchChanged(f"the document type {kind!r} is not in the list")
        source = self.kind.removesuffix("_input")
        self._post(
            source,
            source,
            f"{source} {source.removesuffix('sortDropdown')}selectedSorts",
            {
                self.kind: values[0],
                "jakarta.faces.behavior.event": "change",
                "jakarta.faces.partial.event": "change",
            },
        )

    @staticmethod
    def _one(names: list[str], ending: str) -> str:
        found = [n for n in names if n.endswith(":" + ending)]
        if len(found) != 1:
            raise SearchChanged(f"the field {ending} is not on the form")
        return found[0]

    def _ask(self, method: str, url: str, **kwargs) -> str:
        resp = send(
            method, url, session=self.session, delay=PAUSE, timeout=90, **kwargs
        )
        if resp is None:
            raise NoAnswer(f"{SITE} did not answer the search")
        resp.encoding = "utf-8"
        return resp.text

    def _post(self, source: str, execute: str, render: str, more: dict) -> str:
        """A partial JSF request; the HTML of the parts it updated."""
        body = self._ask(
            "POST",
            self.url,
            headers={"Faces-Request": "partial/ajax"},
            data={
                **self.fields,
                "jakarta.faces.partial.ajax": "true",
                "jakarta.faces.source": source,
                "jakarta.faces.partial.execute": execute,
                "jakarta.faces.partial.render": render,
                **more,
            },
        )
        try:
            updates = etree.fromstring(body.encode("utf-8"), SAFE_XML).findall(
                ".//update"
            )
        except etree.XMLSyntaxError as exc:
            raise SearchChanged("the search did not answer in the known form") from exc
        for part in updates:
            if "ViewState" in (part.get("id") or ""):
                self.fields["jakarta.faces.ViewState"] = part.text or ""
        return "".join(
            part.text or ""
            for part in updates
            if (part.get("id") or "").endswith((":resultsPanel", ":resultsTable"))
        )

    def between(self, start: date, end: date) -> list[Found]:
        """The stenograms registered from `start` to `end`, both included."""
        found: list[Found] = []
        while start <= end:
            last = min(start + WINDOW, end)
            found += self._window(start, last)
            start = last + timedelta(days=1)
        return found

    def submit(self, start: date, end: date) -> str:
        """One search by registration date: the results panel, with its first rows."""
        pane = f"{self.form}:searchParamPane"
        return self._post(
            self.button,
            "@all",
            f"{pane} {self.form}:resultsPanel navBarForm navForm",
            {
                self.button: self.button,
                self.kind: "",  # chosen in the first request
                self.since: start.isoformat(),
                self.until: end.isoformat(),
            },
        )

    def page(self, first: int) -> str:
        """PAGE_ROWS rows of the last search from row `first` on, as the table's own
        page buttons ask for them; about 75 KB, where a search is 2 MB."""
        table = f"{self.form}:resultsTable"
        return self._post(
            table,
            table,
            table,
            {
                table: table,
                f"{table}_pagination": "true",
                f"{table}_first": str(first),
                f"{table}_rows": str(PAGE_ROWS),
                f"{table}_rppDD": str(PAGE_ROWS),
                f"{table}_skipChildren": "true",
                f"{table}_encodeFeature": "true",
            },
        )

    def _window(self, start: date, end: date) -> list[Found]:
        found, total = read_results(self.submit(start, end))
        if len(found) == total:
            return found
        if start == end:
            raise SearchChanged(f"{total} results on {start}, {len(found)} shown")
        middle = start + (end - start) // 2
        return self._window(start, middle) + self._window(
            middle + timedelta(days=1), end
        )


def read_results(results: str) -> tuple[list[Found], int]:
    """The stenograms in one answer, and how many the search says there are."""
    total = ROW_COUNT.search(results)
    if not total:
        raise SearchChanged("the results table is missing")
    found = []
    try:
        table = LH.fromstring(f"<div>{results}</div>")
    except etree.ParserError as exc:
        raise SearchChanged("the results table could not be parsed") from exc
    for row in table.xpath(".//tr[@data-rk]"):
        cells = [" ".join(td.text_content().split()) for td in row.findall("td")]
        guid = row.get("data-rk")
        number = re.search(r"posėdžio Nr\.\s*(\d+) stenograma", " ".join(cells))
        days = [c for c in cells if re.fullmatch(r"\d{4}-\d\d-\d\d", c)]
        if KIND not in cells or not number or len(days) != 1:
            raise SearchChanged(f"a result reads differently: {' | '.join(cells)}")
        if not re.fullmatch(r"[0-9a-f]{32}", guid):
            raise SearchChanged(f"a document id reads differently: {guid}")
        url = f"{SITE}/portal/legalAct/lt/TAK/{guid}"
        found.append(Found(int(number[1]), date.fromisoformat(days[0]), url))
    return found, int(total[1])


# --------------------------------------------------------------------- text


def heading(document: str) -> dict | None:
    """The sitting a stenogram names in its title: number, kind and date."""
    match = HEADING.search(stenograms.front(document))
    if not match or match["month"].lower() not in MONTHS:
        return None
    month = MONTHS.index(match["month"].lower()) + 1
    return {
        "number": match["number"],
        "kind": KINDS.get(match["kind"].lower(), "Posėdis"),
        "date": date(int(match["year"]), month, int(match["day"])).isoformat(),
    }


def _write_json(path: Path, data) -> None:
    part = path.with_name(f"{path.name}.part")
    part.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    part.replace(path)


def harvest(gaps: Iterable[date] = ()) -> dict:
    """Download the stenograms registered since the newest one known, those of the
    days in `gaps`, where an older one is missing, and again those still drafts."""
    with stenograms.LOCK.open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SystemExit(
                "another Seimas harvest is running; one at a time"
            ) from exc
        today = datetime.now(VILNIUS).date()
        known = stenograms.stenogram_sittings()
        newest = max((s["starts_at"].date() for s in known), default=today)
        listing = {s["url"]: s for s in stenograms.listed()}
        search, start = Search(), newest - OVERLAP
        found = search.between(start, today)
        reached = date.min
        for day in sorted(gaps):
            if reached < day < start:
                reached = min(day + WINDOW, start - timedelta(days=1))
                found += search.between(day, reached)
        urls = {f.url: f.number for f in found}
        # Those known before and still drafts, however old.
        for s in known:
            urls.setdefault(s["stenogram_url"], int(s["number"] or 0))
        stale = {
            url
            for url in urls
            if stenograms.needs_download(url, listing.get(url), today)
        }
        # A text downloaded by a run that then failed is cached, but not listed yet.
        searched = {f.url for f in found}
        wanted = [
            (url, number)
            for url, number in urls.items()
            if url in stale or (url in searched and url not in listing)
        ]
        failed, started = [], time.monotonic()
        for n, (url, number) in enumerate(wanted, 1):
            body = fetch(
                stenograms.text_url(url),
                suffix=".html",
                force=url in stale,
                timeout=90,
                valid=stenograms.readable,
            )
            if body is None:
                failed.append(url)
            elif url in searched:
                sitting = heading(body)
                if sitting is None or int(sitting["number"]) != number:
                    raise SearchChanged(f"{url} is not headed as sitting {number}")
                listing[url] = {"url": url, **sitting}
            state = {
                "stenogram": n,
                "of": len(wanted),
                "failed": len(failed),
                "elapsed_min": round((time.monotonic() - started) / 60, 1),
                "failed_urls": failed[:20],
            }
            _write_json(stenograms.STATUS, state)
            print(json.dumps(state), flush=True)
        rows = sorted(listing.values(), key=lambda s: (s["date"], int(s["number"])))
        _write_json(stenograms.LISTING, rows)
        return {"found": len(found), "downloaded": len(wanted) - len(failed)} | (
            {"failed": failed} if failed else {}
        )


# -------------------------------------------------------------------- check


def voted_sittings(rows: list[dict]) -> dict[int, date]:
    """Sitting number -> its first day, from data.gov.lt's votes. A few votes
    carry no number."""
    sittings: dict[int, date] = {}
    for r in rows:
        if r["posedzio_nr"] is None:
            continue
        number = int(r["posedzio_nr"])
        day = datetime.fromisoformat(r["balsavimo_pradzia"]).date()
        sittings[number] = min(day, sittings.get(number, day))
    return sittings


def missing(voted: dict[int, date], known: set[int], today: date) -> dict[int, date]:
    """The sittings with votes whose stenogram should be out by now and is not."""
    return {
        number: day
        for number, day in sorted(voted.items())
        if number not in known and today - day > LATE
    }


def problems(today: date) -> list[str]:
    """What is wrong, in sentences for the project's owner; empty when all is well."""
    out = []
    listed: list[Found] | None = None
    try:
        search = Search()
        first, last, numbers = KNOWN
        if not numbers <= {f.number for f in search.between(first, last)}:
            raise SearchChanged("it no longer finds stenograms known to be there")
        listed = search.between(today - LOOK_BACK, today)
        newest = max(listed, key=lambda f: f.registered, default=None)
        if newest:
            body = fetch(
                stenograms.text_url(newest.url), suffix=".html", force=True, timeout=90
            )
            if body is None:
                out.append(f"The text of a stenogram did not open: {newest.url}")
            elif not stenograms.readable(body) or heading(body) is None:
                out.append(f"The text of a stenogram reads differently: {newest.url}")
    except Blocked:
        out.append("e-seimas.lrs.lt is blocking automated requests.")
    except NoAnswer:
        out.append("e-seimas.lrs.lt did not answer, or answered with an error.")
    except SearchChanged as exc:
        out.append(f"The search page of e-seimas.lrs.lt has changed: {exc}.")
    try:
        votes = portal.get(portal.sittings_url(today - LOOK_BACK), force=True)
    except (RuntimeError, Blocked):
        out.append(
            "data.gov.lt did not answer, so missing sittings could not be looked for."
        )
        return out
    if listed is not None:
        late = missing(voted_sittings(votes), {f.number for f in listed}, today)
        out += [
            f"Sitting {number} was on {day}, but no stenogram was found."
            for number, day in late.items()
        ]
    return out


def check(args: argparse.Namespace) -> None:
    found = problems(datetime.now(VILNIUS).date())
    text = "\n".join(f"- {p}" for p in found) or "Stenograms: everything works."
    print(text)
    if args.report:
        args.report.write_text(text + "\n", "utf-8")
    if found:
        raise SystemExit(1)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("harvest", help="list and download new stenograms")
    sub.add_parser("check", help="test the search and look for gaps").add_argument(
        "--report", type=Path, help="also write the result to this file"
    )
    args = ap.parse_args(argv)
    if args.command == "check":
        check(args)
    else:
        print(json.dumps(harvest(), indent=2))


if __name__ == "__main__":
    main()
