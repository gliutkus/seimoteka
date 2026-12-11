"""Voice samples from the oath ceremony, named twice over.

At the first sitting of a term each MP is called by name, reads the oath alone,
and the chair announces that they have sworn it. The oath starts with the MP's
own name: "Aš, Vardas Pavardė, prisiekiu ... Tepadeda man Dievas!" Every oath has
the same words, so the n-gram alignment of ordinary sittings cannot place them.
Instead:

1. Whisper's timed words give each spoken oath: from "aš", a name of at most
   MAX_NAME_WORDS words, "prisiekiu", to "Dievas" within MAX_OATH seconds.
2. The spoken name must match one MP of the roster clearly (diacritics folded,
   similarity at least MIN_NAME_RATIO and MIN_NAME_MARGIN above the next MP).
3. The stenogram must record that MP swearing (called with "kviečiu prisiekti",
   then an oath turn), and the matched oaths must run in the stenogram's order.
   An MP heard twice is dropped.

Only an oath where the spoken name and the stenogram agree becomes a voice
sample, so no person needs to review it. MPs who gave up the mandate before the
ceremony never swore and get nothing here. From files/:

    uv run --group youtube --group asr python -m ingest.interviews.oaths run
"""

from __future__ import annotations

import argparse
import bisect
from difflib import SequenceMatcher

import psycopg

from .. import config
from ..names import normal
from . import profiles, sittings

WORK = sittings.ROOT / "oaths"  # apart from sittings, so run() never takes them
MAX_NAME_WORDS = 5
MAX_OATH = 60.0  # seconds from "aš" to "Dievas"
MIN_NAME_RATIO = 0.85
MIN_NAME_MARGIN = 0.10
CEREMONY = "priesaik"  # in the video title
INTERPRETED = "kalba)"  # "(anglų kalba)": the interpreted stream


def sworn(turns: list[dict]) -> list[int]:
    """MP ids in the order the stenogram records them swearing: an MP's oath turn
    right after the chair's "kviečiu prisiekti"."""
    order = []
    for before, turn in zip(turns, turns[1:], strict=False):
        called = "kviečiu" in before["tokens"] and "prisiekti" in before["tokens"]
        oath = turn["tokens"][:1] == ["priesaika"] or "prisiekiu" in turn["tokens"]
        if called and oath and turn["mp_id"] is not None:
            order.append(turn["mp_id"])
    return order


def spoken_oaths(words: list[dict]) -> list[dict]:
    """Each oath heard: the name said between "aš" and "prisiekiu", and its span
    up to "dievas"."""
    found = []
    for i, w in enumerate(words):
        if w["w"] != "aš":
            continue
        j = next(
            (k for k in range(i + 2, min(i + 2 + MAX_NAME_WORDS, len(words)))
             if words[k]["w"] == "prisiekiu"),
            None,
        )  # fmt: skip
        if j is None:
            continue
        end = next(
            (k for k in range(j + 1, len(words))
             if words[k]["w"] == "dievas"
             or words[k]["start"] - w["start"] > MAX_OATH),
            None,
        )  # fmt: skip
        if end is None or words[end]["w"] != "dievas":
            continue
        found.append({"said": " ".join(x["w"] for x in words[i + 1 : j]),
                      "start": w["start"], "end": words[end]["end"]})  # fmt: skip
    return found


def who(said: str, members: dict[int, str]) -> int | None:
    """The one MP whose name the spoken name clearly is, or None."""
    heard = normal(said)
    scored = sorted(
        ((SequenceMatcher(None, heard, normal(name)).ratio(), mp)
         for mp, name in members.items()),
        reverse=True,
    )  # fmt: skip
    if not scored or scored[0][0] < MIN_NAME_RATIO:
        return None
    if len(scored) > 1 and scored[0][0] - scored[1][0] < MIN_NAME_MARGIN:
        return None
    return scored[0][1]


def in_order(ranks: list[int]) -> list[int]:
    """Indexes of a longest strictly increasing subsequence of ranks."""
    tails, prev = [], [-1] * len(ranks)
    for n, r in enumerate(ranks):
        k = bisect.bisect_left([ranks[i] for i in tails], r)
        if k:
            prev[n] = tails[k - 1]
        if k == len(tails):
            tails.append(n)
        else:
            tails[k] = n
    chain, n = [], tails[-1] if tails else -1
    while n != -1:
        chain.append(n)
        n = prev[n]
    return chain[::-1]


def oath_spans(turns, words, members: dict[int, str]) -> list[dict]:
    """The oaths where the spoken name and the stenogram name the same MP."""
    rank = {mp: i for i, mp in enumerate(sworn(turns))}
    heard = [(o, who(o["said"], members)) for o in spoken_oaths(words)]
    heard = [(o, mp) for o, mp in heard if mp in rank]
    times = [mp for _, mp in heard]
    heard = [(o, mp) for o, mp in heard if times.count(mp) == 1]
    kept = [heard[n] for n in in_order([rank[mp] for _, mp in heard])]
    return [{"name": members[mp], "mp_id": mp, "said": o["said"],
             "start": o["start"] + sittings.EDGE,
             "end": o["end"] - sittings.EDGE} for o, mp in kept]  # fmt: skip


def ceremonies(conn) -> list[tuple[int, str]]:
    """(stenogram id, video id) for each oath ceremony stream on the channel that
    shares its date with exactly one stenogram."""
    listing = sittings.read(sittings.ROOT / "channel.json", {})
    docs = conn.execute(
        "SELECT id, title FROM documents WHERE doc_type = 'stenogram'"
    ).fetchall()
    found = []
    for vid, v in listing.items():
        title = v["title"].lower()
        day = sittings.DATE.search(title)
        if CEREMONY not in title or INTERPRETED in title or not day:
            continue
        same = [d for d, t in docs if "-".join(day.groups()) in t]
        if len(same) == 1:
            found.append((same[0], vid))
    return sorted(found)


def run() -> None:
    with psycopg.connect(config.DATABASE_URL) as conn:
        members = dict(conn.execute("SELECT id, full_name FROM mps"))
        for doc_id, vid in ceremonies(conn):
            if profiles.has_samples("sittings", vid):
                print(f"{vid}: already has voice samples", flush=True)
                continue
            folder = WORK / vid
            folder.mkdir(parents=True, exist_ok=True)
            sittings.write(folder / "meta.json", {"video_id": vid, "doc_id": doc_id})
            sittings.fetch_wav(vid, folder)
            turns = sittings.stenogram_turns(conn, doc_id)
            words = sittings.transcribe(folder)
            spans = oath_spans(turns, words, members)
            sittings.write(folder / "spans.json", spans)
            missing = [members[mp] for mp in sworn(turns)
                       if mp not in {s["mp_id"] for s in spans}]  # fmt: skip
            print(f"{vid} (doc {doc_id}): {len(spoken_oaths(words))} oaths heard, "
                  f"{len(spans)} of {len(sworn(turns))} sworn MPs kept; "
                  f"not kept: {', '.join(missing) or 'none'}", flush=True)  # fmt: skip
            sittings.embed_sitting(folder)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("command", choices=["run"])
    p.parse_args(argv)
    run()


if __name__ == "__main__":
    main()
