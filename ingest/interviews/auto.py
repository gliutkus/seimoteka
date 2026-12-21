"""Automatic voice naming: a voice gets an MP's name without a person listening.
See docs/adr/0001-automatic-voice-naming.md.

One rule for every MP. A voice is named when an MP ranks first for it, the score
reaches THRESHOLD and the next MP is at least MARGIN behind. For an MP the title or
description names, EXPECTED is enough: two signs agree. The interview is then
loaded, with the name only on the passages that rank the same MP first by
themselves. It waits for a person instead when another voice may be an MP's but
scores lower, or when an MP its title or description names was not named and may
have been missed. A profile shorter than MIN_SECONDS from MIN_SITTINGS sittings
names nobody.

A voice named here is not a test of the matcher and never becomes a voice sample:
nobody confirmed it. If a person finds a wrong name, naming stops until the rule is
looked at again.
"""

from __future__ import annotations

from collections import Counter
from functools import lru_cache

from . import jobs, profiles, shadow, store

BY_VOICE = "voice"  # job["named_by"] when no person assigned the voices
MIN_SECONDS = 120
MIN_SITTINGS = 3
THRESHOLD = 0.70
EXPECTED = 0.55
MARGIN = 0.15
CONFIRMED = 3  # interviews where a person confirmed an MP, then nobody is asked


def ready_mps() -> set[int]:
    """MPs whose profile is long enough to compare, in every chosen model."""
    return set.intersection(
        *(
            {
                mp
                for mp, row in profiles.coverage(model).items()
                if row["seconds"] >= MIN_SECONDS and row["sittings"] >= MIN_SITTINGS
            }
            for model in profiles.CHOSEN
        )
    )


def expected_mps(job: dict) -> set[int]:
    """The MPs its title or description names, or a person said take part."""
    return {p["mp_id"] for p in job["participants"] if p.get("mp_id")}


def voices_named(matched: dict, ready: set[int], expected: set[int]) -> dict[str, int]:
    """Voice -> MP, for the voices the rule names."""
    out = {}
    for voice, row in matched["voices"].items():
        if row.get("host") or not row.get("top"):  # a known host is not an MP
            continue
        mp, score = row["top"][0]
        second = row["top"][1][1] if len(row["top"]) > 1 else 0.0
        enough = EXPECTED if mp in expected else THRESHOLD
        if mp in ready and score >= enough and round(score - second, 3) >= MARGIN:
            out[voice] = mp
    return out


def decide(job: dict, ready: set[int]) -> dict[str, int]:
    """The voices to name in a job under review, or nothing when a person should
    review it."""
    matched = shadow.current(job)
    if (
        job["state"] != "review"
        or not matched
        or matched.get("matcher") != shadow.VERSION
        or job.get("assignment")
        or job.get("draft_names")
        or job.get("auto_rejected")
    ):
        return {}
    expected = expected_mps(job)
    named = voices_named(matched, ready, expected)
    unsure = any(
        row.get("pick") is not None and voice not in named
        for voice, row in matched["voices"].items()
    )
    firsts = {row["top"][0][0] for row in matched["voices"].values() if row.get("top")}
    missing = expected - set(named.values())
    # A title often names an MP who is only talked about. One with a profile whom
    # no voice resembles most is not there; any other may have been missed.
    if unsure or missing & firsts or missing - ready:
        return {}
    return named


def wrong_names(all_jobs: list[dict], ready: set[int]) -> list[tuple[str, str]]:
    """(video, voice) where the rule names an MP and a person disagreed: they gave
    the voice to someone else, or marked the name wrong. A voice merely left
    unnamed is not evidence against the rule. A stricter rule, or a review that
    gives the voice to the same MP after all, settles it."""
    out = []
    for job in all_jobs:
        matched = job.get("shadow") or {}
        marked = job.get("auto_wrong")
        if "voices" not in matched or not (
            marked or (job["state"] == "loaded" and job.get("named_by") != BY_VOICE)
        ):
            continue
        for voice, mp in voices_named(matched, ready, expected_mps(job)).items():
            index = (job.get("assignment") or {}).get(voice)
            if job.get("named_by") == BY_VOICE:
                index = None  # the rule's own answer settles nothing
            if (marked and index is None) or (
                index is not None and shadow.reviewer_mp(job, index) != mp
            ):
                out.append((job["video_id"], voice))
    return out


def stopped_by() -> list[str]:
    """The videos whose wrong names keep automatic naming switched off."""
    return sorted({vid for vid, _ in wrong_names(jobs.all_jobs(), ready_mps())})


def name(job: dict, members: dict[str, int], ready: set[int] | None = None) -> bool:
    """Assign the voices the rule names. False leaves the job to a person."""
    ready = ready_mps() if ready is None else ready
    named = decide(job, ready)
    if not named or wrong_names(jobs.all_jobs(), ready):
        return False
    roster = {mp: full for full, mp in members.items()}
    if not set(named.values()) <= set(roster):
        return False
    people = list(job["participants"])
    for mp in sorted(set(named.values())):
        if all(p.get("mp_id") != mp for p in people):
            people.append({"name": roster[mp], "mp_id": mp})
    index = {p["mp_id"]: i for i, p in enumerate(people) if p.get("mp_id")}
    jobs.update(
        job,
        participants=people,
        assignment={
            str(v["voice"]): index.get(named.get(str(v["voice"])))
            for v in job["voices"]
        },
        named_by=BY_VOICE,
        reviewed_at=None,
    )
    return True


def name_and_load(video_id: str) -> dict:
    """Name and load one job if the rule allows; otherwise it stays in review."""
    import psycopg

    from .. import config

    job = jobs.read_job(video_id)
    with psycopg.connect(config.DATABASE_URL) as conn:
        members = jobs.roster(conn)
    if not name(job, members):
        return job
    job = store.load(video_id)
    if job["state"] != "loaded":  # the load failed: leave no unconfirmed names
        job = jobs.update(job, assignment={}, named_by=None)
    return job


def kept_passages(job: dict, utterances: list[dict]) -> list[dict]:
    """The transcript with a voice only on the passages that keep their MP's name:
    those ranking the same MP first by themselves. The rest has no speaker."""
    kept = {
        p["i"] for p in shadow.passage_outcome(job, utterances) if p["result"] == "kept"
    }
    assignment = job.get("assignment") or {}
    return [
        u
        if i in kept or assignment.get(str(u["voice"])) is None
        else {**u, "voice": None}
        for i, u in enumerate(utterances)
    ]


def to_check(job: dict) -> list[dict]:
    """For each MP named by voice, the longest passage, for a person to check."""
    return _to_check(job["video_id"], job.get("loaded_at"))


@lru_cache(maxsize=1024)
def _to_check(video_id: str, _loaded_at: str | None) -> list[dict]:
    # A loaded interview does not change, and the page asks every few seconds.
    job = jobs.read_job(video_id)
    matched = shadow.current(job) or {}
    utterances = shadow.read_utterances(video_id)
    best: dict[int, dict] = {}
    for p in matched.get("passages", []):
        mp = shadow.reviewer_mp(job, (job.get("assignment") or {}).get(p["voice"]))
        if mp is None or p["top"][0] != mp or p["i"] >= len(utterances):
            continue
        if mp not in best or p["seconds"] > best[mp]["seconds"]:
            best[mp] = p
    names = {p.get("mp_id"): p["name"] for p in job["participants"]}
    out = []
    for mp, p in best.items():
        u = utterances[p["i"]]
        out.append(
            {
                "name": names[mp],
                "mp_id": mp,
                "score": matched["voices"][p["voice"]]["top"][0][1],
                "start": u["start"],
                "end": u["end"],
                "text": u["text"],
                "url": jobs.watch_url(video_id, u["start"]),
            }
        )
    return sorted(out, key=lambda p: p["start"])


def confirmed_mps(all_jobs: list[dict]) -> set[int]:
    """MPs whose voice a person has confirmed in CONFIRMED interviews, by naming it
    or by checking a name the rule gave. Their names are not asked about again."""
    times: Counter[int] = Counter()
    for job in all_jobs:
        by_person = job.get("named_by") != BY_VOICE or job.get("auto_checked_at")
        if job["state"] == "loaded" and by_person:
            voices = (job.get("assignment") or {}).values()
            times.update({shadow.reviewer_mp(job, i) for i in voices} - {None})
    return {mp for mp, n in times.items() if n >= CONFIRMED}


def needs_check(job: dict, confirmed: set[int]) -> bool:
    """Whether a person should still listen to the names the rule gave."""
    if job.get("named_by") != BY_VOICE or job.get("auto_checked_at"):
        return False
    voices = (job.get("assignment") or {}).values()
    return bool({shadow.reviewer_mp(job, i) for i in voices} - {None} - confirmed)


def mark_right(job: dict) -> dict:
    """A person listened to the passages to check and agrees with the names."""
    if job["state"] != "loaded" or job.get("named_by") != BY_VOICE:
        raise ValueError("this interview was not named by voice")
    return jobs.update(job, auto_checked_at=jobs.now())


def mark_wrong(job: dict) -> dict:
    """A person heard someone else: the interview is taken out for review, and
    nothing more is named automatically until the mistake is settled."""
    if job["state"] != "loaded" or job.get("named_by") != BY_VOICE:
        raise ValueError("this interview was not named by voice")
    # Written first: if taking it out fails, naming has stopped all the same.
    jobs.update(job, auto_wrong=True, auto_checked_at=None)
    return store.remove(job["video_id"]) or job
