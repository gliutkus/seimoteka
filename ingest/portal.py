"""Term-10 votes from the national open data portal (data.gov.lt).

    uv run python -m ingest.portal harvest   # download; one request per month
    uv run python -m ingest.portal check     # every vote both sources have
    uv run python -m ingest.portal load      # the votes the Seimas record lacks

Since September 2026 lrs.lt refuses automated requests. The Seimas chancellery
publishes the same votes, under the same ids, as the dataset
datasets/gov/lrsk/balsavimai. It is second to the record read from lrs.lt
(ingest.seimas), which wins wherever its vote page was read, because:

- it lacks some votes (`check` counts them);
- it lists only the members who voted. A member of the last roster read from
  lrs.lt is listed as not voting only if they cast a vote that day or later: that
  shows they still held their seat. After that day nothing is said of them,
  because they may have left the Seimas since that roster;
- fractions are those of that roster, and a member who joined since is in the
  totals but not among the individual choices (no official id to file them under);
- its verdict codes are not the published words (RESULTS);
- no vote page can be compared with it.

Votes loaded from here have votes.record_source = 'portal', and the answers and
the vote page say so.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import psycopg

from . import config, seimas
from .http import fetch
from .names import normal

BASE = "https://get.data.gov.lt/datasets/gov/lrsk/balsavimai"
FIRST_MONTH = date(2024, 11, 1)
LIMIT = 100_000  # rows asked for at once; a full answer means rows were cut
CHOICES = {"1": "uz", "2": "pries", "3": "susilaike"}
ALTERNATIVE = {"1": "a", "2": "b", "3": "susilaike"}
# (kind, verdiktas) -> the result the vote page publishes. The portal's words
# mislead: its "nepritarta" is a vote that reached no decision, and "P" a
# rejection, or motion B winning. Derived from every vote whose page was read
# (3,356 on 2026-12-18, no exception); `check` stops at the first one.
RESULTS = {
    ("standard", "pritarta"): "pritarta",
    ("standard", "P"): "nepritarta",
    ("standard", "nepritarta"): "sprendimas nepriimtas",
    ("alternative", "pritarta"): "pritarta formuluotei A",
    ("alternative", "P"): "pritarta formuluotei B",
    ("alternative", "nepritarta"): "sprendimas nepriimtas",
}
SAME_PERSON = 50  # votes in common before a differently written name is matched
# Also in db/schema.sql; applied here alone so that a load changes nothing else.
COLUMN_SQL = """
    ALTER TABLE votes ADD COLUMN IF NOT EXISTS record_source TEXT NOT NULL
    DEFAULT 'seimas' CHECK (record_source IN ('seimas', 'portal'))
"""

COLUMN_EXISTS = (
    "SELECT 1 FROM pg_attribute WHERE attrelid = 'votes'::regclass "
    "AND attname = 'record_source' AND NOT attisdropped"
)


def votes_url() -> str:
    return f'{BASE}/Balsavimas/:format/json?kadencijos_id="10"&limit({LIMIT})'


def sittings_url(since: date) -> str:
    """The sitting of every vote since a day."""
    return (
        f'{BASE}/Balsavimas/:format/json?kadencijos_id="10"'
        f'&balsavimo_pradzia>="{since}"'
        f"&select(balsavimo_pradzia,posedzio_nr)&limit({LIMIT})"
    )


def choices_url(start: date, end: date) -> str:
    return (
        f'{BASE}/IndividualusBalsavimai/:format/json?kadencijos_id="10"'
        f'&iraso_laikas>="{start}"&iraso_laikas<"{end}"'
        "&select(balsavimo_id,seimo_narys,seimo_nario_id,rezultatas)"
        f"&limit({LIMIT})"
    )


def months(today: date) -> list[tuple[date, date]]:
    out, start = [], FIRST_MONTH
    while start <= today:
        end = (start + timedelta(days=32)).replace(day=1)
        out.append((start, end))
        start = end
    return out


def complete(body: str) -> bool:
    """A whole JSON answer, not an error or a list cut at LIMIT."""
    try:
        return len(json.loads(body)["_data"]) < LIMIT
    except (ValueError, KeyError, TypeError):
        return False


def get(url: str, *, force: bool = False, offline: bool = False) -> list[dict]:
    body = fetch(
        url, suffix=".json", force=force, offline=offline, timeout=120, valid=complete
    )
    if body is None:
        raise RuntimeError(f"no complete answer from the open data portal: {url}")
    return json.loads(body)["_data"]


def harvest(args: argparse.Namespace | None = None) -> None:
    today = datetime.now(seimas.VILNIUS).date()
    print(f"{len(get(votes_url(), force=True)):,} votes", flush=True)
    for start, end in months(today):
        rows = get(choices_url(start, end), force=today - end <= seimas.RECENT)
        print(f"{start:%Y-%m}: {len(rows):,} choices", flush=True)


# ------------------------------------------------------------------ reading


@dataclass
class Ballot:
    """A portal vote in the record's terms. `choices` is keyed by the portal's id
    for the person; it is empty when no individual results are published (agreed
    without a vote, or a secret ballot)."""

    id: int
    voted_at: datetime
    question: str | None
    formulation: str | None
    alternative: str | None
    verdict: str | None
    tally: tuple[int, int, int]
    agenda_item_id: int | None
    source_url: str
    choices: dict[str, str] = field(default_factory=dict)

    @property
    def kind(self) -> str:
        return "alternative" if self.alternative else "standard"

    @property
    def result(self) -> str | None:
        return RESULTS.get((self.kind, self.verdict))


def stage_id(url: str | None) -> int | None:
    tail = (url or "").rpartition("p_kl_stad_id=")[2]
    return int(tail) if tail.lstrip("-").isdigit() else None


def read() -> tuple[dict[int, Ballot], dict[str, str]]:
    """The harvested votes by id, and each person's name by the portal's id."""
    ballots = {}
    for r in get(votes_url(), offline=True):
        when = datetime.fromisoformat(r["balsavimo_pradzia"])
        ballots[int(r["balsavimo_id"])] = Ballot(
            id=int(r["balsavimo_id"]),
            voted_at=when.replace(tzinfo=seimas.VILNIUS),
            question=seimas.clean(r["darb_klausimas"]) or None,
            formulation=seimas.clean(r["balsavimo_klausimas"]) or None,
            alternative=seimas.clean(r["balsavimo_klausimas_alt"]) or None,
            verdict=r["verdiktas"],
            tally=(r["uz"] or 0, r["pries"] or 0, r["susilaike"] or 0),
            agenda_item_id=stage_id(r["suvestine"]),
            source_url=f"{BASE}/Balsavimas/{r['_id']}",
        )
    names: dict[str, str] = {}
    today = datetime.now(seimas.VILNIUS).date()
    span = months(today)
    for idx, (start, end) in enumerate(span):
        try:
            choice_rows = get(choices_url(start, end), offline=True)
        except RuntimeError:
            # Harvest ran before midnight on the last day of the previous month.
            if idx == len(span) - 1:
                continue
            raise
        for r in choice_rows:
            ballot = ballots.get(int(r["balsavimo_id"]))
            if ballot is None:
                continue
            codes = ALTERNATIVE if ballot.alternative else CHOICES
            choice = codes.get(r.get("rezultatas"))
            if choice is None:
                continue
            ballot.choices[r["seimo_nario_id"]] = choice
            names[r["seimo_nario_id"]] = r["seimo_narys"]
    return ballots, names


def recorded(conn) -> dict[int, dict]:
    """The votes read from lrs.lt with the choices cast in them."""
    votes = {
        r[0]: {
            "time": r[1],
            "tally": r[2:5],
            "individual": r[5],
            "page_read": r[6] is not None,
            "kind": r[6],
            "result": r[7],
            "choices": {},
        }
        for r in conn.execute(
            "SELECT id, voted_at, total_for, total_against, total_abstain, "
            "has_individual_results, kind, result FROM votes WHERE source_url NOT LIKE "
            "%s",
            (BASE + "%",),
        )
    }
    for vote_id, mp_id, choice in conn.execute(
        "SELECT vote_id, mp_id, choice FROM mp_votes WHERE choice <> 'nebalsavo'"
    ):
        if vote_id in votes:
            votes[vote_id]["choices"][mp_id] = choice
    return votes


def people(ballots, names, votes, roster: dict[int, str]) -> dict[str, int]:
    """The portal's person id -> MP id: by the name as written, else by the only MP
    who cast the same choice in every vote both sources have. One MP's surname
    is shorter on the portal than on the roster."""
    by_name = {normal(name): mp_id for mp_id, name in roster.items()}
    found = {p: by_name[normal(n)] for p, n in names.items() if normal(n) in by_name}
    for person in names.keys() - found.keys():
        common = [
            (votes[i]["choices"], b.choices[person])
            for i, b in ballots.items()
            if person in b.choices and i in votes
        ]
        if len(common) < SAME_PERSON:
            continue
        free = roster.keys() - set(found.values())
        same = [m for m in free if all(c.get(m) == choice for c, choice in common)]
        if len(same) == 1:
            found[person] = same[0]
    return found


# ----------------------------------------------------------------- checking


def compare(ballots, who: dict[str, int], votes) -> tuple[Counter, Counter]:
    """(counts, disagreements) over the votes both sources have."""
    counts, wrong = Counter(), Counter()
    for vote_id, vote in votes.items():
        if not vote["individual"]:
            continue
        ballot = ballots.get(vote_id)
        if ballot is None:
            counts["votes the portal lacks"] += 1
            continue
        counts["votes compared"] += 1
        if ballot.voted_at != vote["time"]:
            wrong["time differs"] += 1
        if ballot.tally != tuple(vote["tally"]):
            wrong["tally differs"] += 1
        # Where the page was not read, motions A and B were loaded as for/against.
        turned = {"a": "uz", "b": "pries"} if not vote["page_read"] else {}
        cast = {
            who.get(p, p): turned.get(choice, choice)
            for p, choice in ballot.choices.items()
        }
        counts["choices compared"] += len(cast.keys() | vote["choices"].keys())
        wrong["choice differs"] += sum(
            cast.get(m) != vote["choices"].get(m)
            for m in cast.keys() | vote["choices"].keys()
        )
        if vote["page_read"]:
            if ballot.kind != vote["kind"]:
                wrong["kind differs"] += 1
            if vote["result"] and ballot.result != vote["result"]:
                wrong["result differs"] += 1
    for ballot in ballots.values():
        if ballot.verdict and ballot.result is None:
            wrong["unknown verdict"] += 1
        if ballot.choices and len(ballot.choices) != sum(ballot.tally):
            wrong["choices do not add up to the tally"] += 1
    return counts, +wrong


def examine(conn) -> tuple:
    ballots, names = read()
    votes = recorded(conn)
    roster = dict(conn.execute("SELECT id, full_name FROM mps").fetchall())
    who = people(ballots, names, votes, roster)
    return ballots, names, votes, who


def check(conn) -> dict:
    """Compare the portal with the record from lrs.lt, in the shape ingest.update
    expects: any disagreement stops the load."""
    ballots, _, votes, who = examine(conn)
    counts, wrong = compare(ballots, who, votes)
    if not counts["votes compared"]:
        wrong["no vote to compare with"] = 1
    return {
        "source": "portal",
        "rows_compared": counts["choices compared"],
        "votes_compared": counts["votes compared"],
        "votes_lacking": counts["votes the portal lacks"],
        "new_problems": dict(wrong),
    }


# ------------------------------------------------------------------ loading


def last_cast(ballots, who: dict[str, int]) -> dict[int, datetime]:
    """When each MP last cast a vote: until then they certainly held their seat."""
    last: dict[int, datetime] = {}
    for ballot in ballots.values():
        for person in ballot.choices:
            if mp_id := who.get(person):
                last[mp_id] = max(last.get(mp_id, ballot.voted_at), ballot.voted_at)
    return last


def member_rows(ballot: Ballot, who, seats, last, fractions) -> list[tuple]:
    """(vote, MP, choice, fraction) for the members who voted, and for those who
    did not but voted later, or on the same day. `seats` holds each MP's first day."""
    day = ballot.voted_at.date()
    cast = {who[p]: choice for p, choice in ballot.choices.items() if p in who}
    silent = {
        mp_id: "nebalsavo"
        for mp_id, first in seats.items()
        if mp_id not in cast
        and first <= day
        and mp_id in last
        and last[mp_id].date() >= day
    }
    return [
        (ballot.id, mp_id, choice, fraction_on(fractions.get(mp_id, ()), day))
        for mp_id, choice in {**cast, **silent}.items()
    ]


def fraction_on(memberships, day: date) -> str | None:
    """The one fraction a member belonged to; None on the day they switched."""
    held = {
        a for a, start, end in memberships if start <= day and (not end or day <= end)
    }
    return held.pop() if len(held) == 1 else None


INSERT_SQL = """
    INSERT INTO votes (id, term_id, agenda_item_id, sitting_id, voted_at, question,
        formulation, kind, formulation_a, formulation_b, bill_number, result,
        total_for, total_against, total_abstain, total_voted, total_members,
        source_url, page_url, record_source)
    VALUES (%(id)s, %(term)s, %(item)s,
        (SELECT sitting_id FROM agenda_items WHERE id = %(item)s), %(voted_at)s,
        %(question)s, %(formulation)s, %(kind)s, %(a)s, %(b)s, %(bill)s,
        %(result)s, %(total_for)s, %(total_against)s, %(total_abstain)s,
        %(voted)s, %(members)s, %(source_url)s, %(page_url)s, 'portal')
"""
# A vote whose results came from lrs.lt but whose page was refused: the subject,
# motion, result and fractions are filled in, the choices stay as they are.
FILL_SQL = """
    UPDATE votes SET question = %(question)s, formulation = %(formulation)s,
        kind = %(kind)s, formulation_a = %(a)s, formulation_b = %(b)s,
        bill_number = %(bill)s, result = %(result)s, record_source = 'portal',
        agenda_item_id = coalesce(agenda_item_id, %(item)s)
    WHERE id = %(id)s
"""


def fields(ballot: Ballot, stages: set[int]) -> dict:
    alternative = ballot.alternative is not None
    item = ballot.agenda_item_id
    return {
        "id": ballot.id,
        "item": item if item in stages else None,
        "question": ballot.question,
        "formulation": None if alternative else ballot.formulation,
        "kind": ballot.kind,
        "a": ballot.formulation if alternative else None,
        "b": ballot.alternative,
        "bill": seimas.bill_number(ballot.question, ballot.formulation),
        "result": ballot.result,
    }


def load(conn) -> dict:
    """Add the portal's votes the record lacks, in one transaction. Votes loaded
    from the portal before are replaced; votes read from lrs.lt are kept."""
    ballots, names, votes, who = examine(conn)
    last = last_cast(ballots, who)
    with conn.transaction():
        # Only its owner may alter a table, and the server's job is not (db/roles.sql).
        if not conn.execute(COLUMN_EXISTS).fetchone():
            conn.execute(COLUMN_SQL)
        conn.execute("DELETE FROM votes WHERE source_url LIKE %s", (BASE + "%",))
        stages = {i for (i,) in conn.execute("SELECT id FROM agenda_items")}
        seats = dict(conn.execute("SELECT id, date_from FROM mps").fetchall())
        fractions = defaultdict(list)
        for mp_id, *membership in conn.execute(
            "SELECT mp_id, abbrev, date_from, date_to FROM mp_fractions "
            "JOIN fractions ON fractions.id = fraction_id"
        ):
            fractions[mp_id].append(membership)

        new = [b for i, b in ballots.items() if i not in votes]
        rows, inserts = [], []
        for ballot in new:
            members = (
                member_rows(ballot, who, seats, last, fractions)
                if ballot.choices
                else []
            )
            # As in the Seimas feed, a vote without individual results has no tally.
            tally = ballot.tally if ballot.choices else (0, 0, 0)
            unknown = sum(p not in who for p in ballot.choices)
            rows += members
            inserts.append(
                {
                    **fields(ballot, stages),
                    "term": config.TERM_ID,
                    "voted_at": ballot.voted_at,
                    "total_for": tally[0],
                    "total_against": tally[1],
                    "total_abstain": tally[2],
                    "voted": sum(tally),
                    "members": len(members) + unknown,
                    "source_url": ballot.source_url,
                    "page_url": seimas.vote_page_url(ballot.id),
                }
            )
        unread = [
            i
            for i, v in votes.items()
            if v["individual"] and not v["page_read"] and i in ballots
        ]
        with conn.cursor() as cur:
            cur.executemany(INSERT_SQL, inserts)
            with cur.copy(
                "COPY mp_votes (vote_id, mp_id, choice, fraction_abbrev) FROM STDIN"
            ) as copy:
                for row in rows:
                    copy.write_row(row)
            for i in unread:
                ballot = ballots[i]
                cur.execute(FILL_SQL, fields(ballot, stages))
                if ballot.alternative:
                    cur.execute(
                        "UPDATE mp_votes SET choice = CASE choice WHEN 'uz' THEN 'a' "
                        "WHEN 'pries' THEN 'b' ELSE choice END WHERE vote_id = %s",
                        (i,),
                    )
                day = ballot.voted_at.date()
                mp_ids = list(fractions)
                abbrevs = [fraction_on(fractions[mp_id], day) for mp_id in mp_ids]
                if mp_ids:
                    cur.execute(
                        "UPDATE mp_votes mv SET fraction_abbrev = u.abbrev "
                        "FROM unnest(%s::bigint[], %s::text[]) AS u(mp_id, abbrev) "
                        "WHERE mv.vote_id = %s AND mv.mp_id = u.mp_id",
                        (mp_ids, abbrevs, i),
                    )
            unlisted = sorted({names[p].title() for p in names.keys() - who.keys()})
            meta = {
                "loaded_at": datetime.now(seimas.VILNIUS).isoformat(timespec="seconds"),
                "portal_unlisted": "; ".join(unlisted),
                "vote_source": "portal",
            }
            if ballots:
                newest = min(ballots)
                meta["votes_last_id"] = str(newest)
                meta["votes_last_at"] = ballots[newest].voted_at.isoformat()
            cur.executemany(seimas.META_SQL, list(meta.items()))
    return {
        "added": len(inserts),
        "with_results": sum(bool(b.choices) for b in new),
        "filled": len(unread),
        "unlisted": unlisted,
    }


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("command", choices=("harvest", "check", "load"))
    command = ap.parse_args(argv).command
    if command == "harvest":
        harvest()
        return
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as conn:
        result = check(conn)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result["new_problems"]:
            raise SystemExit("the portal disagrees with the record; nothing loaded")
        if command == "load":
            print(json.dumps(load(conn), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
