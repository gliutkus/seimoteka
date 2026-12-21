"""Shadow mode: the voice matcher answers before review.
See (docs/adr/0001-automatic-voice-naming.md).

After the voices are separated, each voice with at least MIN_VOICE seconds is
embedded and scored against every MP's voice profile. The job records, per voice,
the three best MPs with their scores and the matcher's pick: the best MP when
its score reaches THRESHOLD, otherwise nobody. Only these scores go into
job.json; the voices' vectors go to the local profile store, as unreviewed
samples, and become voice samples only once a person confirms who speaks.

Only blind reviews count towards validation. The administrator may see
preselected suggestions before confirming. The API marks such a review as
assisted before returning any names, even if the reviewer rejects them.
"""

from __future__ import annotations

from collections import defaultdict

from . import hosts, jobs, profiles

VERSION = "+".join(profiles.CHOSEN)
MIN_PASSAGE = 5.0  # seconds a passage needs to be checked on its own
PASSAGE_SECONDS = 30.0  # at most this much of a passage is embedded
# With a confirmed host in the video, one MP named as the guest and one other
# voice, that voice may name the guest at this lower score, if the guest still
# ranks first among all MPs. It has its own count towards the bar (ADR 0001).
ELIMINATION_THRESHOLD = 0.50


def voice_spans(utterances: list[dict]) -> dict[str, list[tuple[float, float]]]:
    spans = defaultdict(list)
    for u in utterances:
        if u.get("voice") is not None:
            spans[str(u["voice"])].append((u["start"], u["end"]))
    return spans


def match(job: dict, utterances: list[dict], wav_path, matcher=None) -> dict:
    """Embed the job's voices, score them and record the result in the job."""
    vid = job["video_id"]
    spans = voice_spans(utterances)
    long_enough = {
        voice: profiles.pieces(sorted(parts), profiles.VOICE_SECONDS)
        for voice, parts in spans.items()
        if sum(e - s for s, e in parts) >= profiles.MIN_VOICE
    }
    long_enough = {v: p for v, p in long_enough.items() if p}
    record, passages = {}, []
    if long_enough:
        order = sorted(long_enough)
        # Each passage long enough is also scored on its own (ADR 0001): a named
        # voice names only the passages that match the same MP by themselves.
        checked = [
            (i, profiles.pieces([(u["start"], u["end"])], PASSAGE_SECONDS))
            for i, u in enumerate(utterances)
            if str(u.get("voice")) in long_enough
            and u["end"] - u["start"] >= MIN_PASSAGE
        ]
        checked = [(i, p) for i, p in checked if p]
        groups = [long_enough[v] for v in order] + [p for _, p in checked]
        wav = profiles.Wav(wav_path)
        try:
            every = profiles.embed_groups(wav, groups)
        finally:
            if hasattr(wav, "close"):
                wav.close()
        vectors = {m: v[: len(order)] for m, v in every.items()}
        items = [{"voice": v, "seconds": round(sum(e - s for s, e in spans[v]))}
                 for v in order]  # fmt: skip
        profiles.save_samples("unreviewed", vid, items, vectors)
        matcher = matcher or profiles.Matcher(exclude=vid)
        scored = matcher.scores(every)
        hosted = matcher.host(vectors) if hasattr(matcher, "host") else []
        for n, (voice, scores) in enumerate(
            zip(order, scored[: len(order)], strict=True)
        ):
            best = scores[0]
            record[voice] = {
                "top": [[m, round(float(s), 3)] for s, m in scores[:3]],
                "pick": best[1] if best[0] >= profiles.THRESHOLD else None,
            }
            host = hosted[n] if n < len(hosted) else None
            # A voice that is a confirmed host's more than any MP's names no MP.
            if host and host[0] >= hosts.SIMILARITY and host[0] > best[0]:
                record[voice].update(pick=None, host=[host[1], round(host[0], 3)])
        for (i, _), scores in zip(checked, scored[len(order) :], strict=True):
            u = utterances[i]
            best = [scores[0][1], round(float(scores[0][0]), 3)]
            passages.append({"i": i, "voice": str(u["voice"]), "top": best,
                             "seconds": round(u["end"] - u["start"], 1)})  # fmt: skip
    for voice in spans:
        record.setdefault(voice, {"top": [], "pick": None, "short": True})
    elimination(job, record)
    return jobs.update(
        job,
        shadow={
            "matcher": VERSION,
            "threshold": profiles.THRESHOLD,
            "round": job.get("round", 0),
            "at": jobs.now(),
            # A voice someone already suggested (a "worth another listen" note)
            # is not a blind review; it is reported apart from the count.
            "blind": not job.get("recheck"),
            "voices": record,
            "passages": passages,
        },
    )


def elimination(job: dict, record: dict) -> None:
    """Mark the one remaining voice beside a confirmed host, when the job names
    exactly one MP and that MP ranks first for the voice at the lower threshold."""
    guests = [p["mp_id"] for p in job["participants"] if p.get("mp_id")]
    hosted = [v for v, r in record.items() if r.get("host")]
    rest = [v for v, r in record.items() if not r.get("host") and not r.get("short")]
    if len(guests) != 1 or not hosted or len(rest) != 1:
        return
    row = record[rest[0]]
    if not row.get("top"):
        return
    mp, score = row["top"][0]
    if mp == guests[0] and score >= ELIMINATION_THRESHOLD:
        row["by_elimination"] = mp


def current(job: dict) -> dict | None:
    """The shadow record for the job's current round of review, if any."""
    shadow = job.get("shadow")
    if shadow and shadow.get("round") == job.get("round", 0):
        return shadow
    return None


def reviewer_mp(job: dict, index: int | None) -> int | None:
    """The MP a reviewer's choice names; a non-MP or nobody is None."""
    if index is None:
        return None
    return job["participants"][index].get("mp_id")


def disagreements(job: dict, chosen: dict[str, int | None]) -> list[str]:
    """Voices where the matcher named an MP and the reviewer chose someone else.
    A voice the matcher left unnamed is a miss, not a disagreement."""
    shadow = current(job)
    if not shadow:
        return []
    out = []
    for voice, row in shadow["voices"].items():
        pick = row.get("pick") or row.get("by_elimination")
        if pick is not None and pick != reviewer_mp(job, chosen.get(voice)):
            out.append(voice)
    return out


def first_answer(job: dict, chosen: dict[str, int | None]) -> dict:
    """Keep the reviewer's answer given before the matcher's was shown."""
    shadow = current(job)
    if shadow is None or "first_answer" in shadow:
        return job
    shadow["first_answer"] = {
        voice: reviewer_mp(job, index) for voice, index in chosen.items()
    }
    shadow["first_answer_at"] = jobs.now()
    return jobs.update(job, shadow=shadow)


def outcome(job: dict) -> dict[str, str]:
    """Per voice, how the matcher's pick compares with the confirmed assignment:
    right (same MP), wrong (another MP than the one who speaks, or an MP where
    the voice is not an MP's), miss (an MP the matcher left unnamed), quiet (no
    MP, and the matcher named nobody). A voice too short to compare was never
    tested, so it is left out."""
    shadow = current(job) or job.get("shadow")
    if not shadow:
        return {}
    assignment = job.get("assignment") or {}
    out = {}
    for voice, row in shadow["voices"].items():
        if row.get("short"):
            continue
        truth = reviewer_mp(job, assignment.get(voice))
        pick = row.get("pick")
        if pick is not None:
            out[voice] = "right" if pick == truth else "wrong"
        else:
            out[voice] = "miss" if truth is not None else "quiet"
    return out


def elimination_outcome(job: dict) -> dict[str, str]:
    """Per voice named by elimination: right or wrong against the assignment."""
    shadow = current(job) or job.get("shadow") or {}
    assignment = job.get("assignment") or {}
    out = {}
    for voice, row in shadow.get("voices", {}).items():
        if row.get("by_elimination") is not None:
            truth = reviewer_mp(job, assignment.get(voice))
            out[voice] = "right" if row["by_elimination"] == truth else "wrong"
    return out


def passage_outcome(job: dict, utterances: list[dict]) -> list[dict]:
    """Each passage of a voice assigned to an MP: kept when, on its own, it ranks
    that MP first; unknown when it ranks someone else first or is too short to
    check. Passages of other voices have no MP to keep."""
    shadow = current(job) or job.get("shadow") or {}
    checked = {p["i"]: p for p in shadow.get("passages", [])}
    assignment = job.get("assignment") or {}
    out = []
    for i, u in enumerate(utterances):
        if u.get("voice") is None:
            continue
        mp = reviewer_mp(job, assignment.get(str(u["voice"])))
        if mp is None:
            continue
        p = checked.get(i)
        out.append({"i": i, "seconds": u["end"] - u["start"],
                    "result": "kept" if p and p["top"][0] == mp else "unknown",
                    "short": p is None})  # fmt: skip
    return out


# --- The tally --------------------------------------------------------------

BAR = 300  # tests in a row with no wrong name before automatic naming (ADR 0001)


def tally(all_jobs: list[dict], utterances_of=None) -> dict:
    """Every confirmed voice the matcher answered for, in the order the voices
    were reviewed. A wrong name resets the run towards BAR."""
    # A voice named automatically was confirmed by nobody, so it tests nothing.
    all_jobs = [j for j in all_jobs if j.get("named_by") != "voice"]
    tests = []
    for job in all_jobs:
        shadow = job.get("shadow") or {}
        if job.get("state") != "loaded" or "voices" not in shadow:
            continue
        for voice, result in outcome(job).items():
            tests.append({"video_id": job["video_id"], "voice": voice,
                          "result": result, "blind": shadow.get("blind", True),
                          "at": job.get("reviewed_at") or ""})  # fmt: skip
    tests.sort(key=lambda t: t["at"])
    eliminated = []
    for job in all_jobs:
        shadow = job.get("shadow") or {}
        if job.get("state") == "loaded" and shadow.get("blind", True):
            eliminated += [(job.get("reviewed_at") or "", r)
                           for r in elimination_outcome(job).values()]  # fmt: skip
    eliminated.sort()
    elimination_run = 0
    for _, result in eliminated:
        elimination_run = 0 if result == "wrong" else elimination_run + 1
    kept = unknown = short = 0
    kept_s = total_s = 0.0
    for job in all_jobs:
        shadow = job.get("shadow") or {}
        if (job.get("state") != "loaded" or "passages" not in shadow
                or not shadow.get("blind", True)):  # fmt: skip
            continue
        utterances = (utterances_of or read_utterances)(job["video_id"])
        for p in passage_outcome(job, utterances):
            kept += p["result"] == "kept"
            unknown += p["result"] == "unknown"
            short += p["short"]
            total_s += p["seconds"]
            kept_s += p["seconds"] if p["result"] == "kept" else 0
    counted = [t for t in tests if t["blind"]]
    run = 0
    for t in counted:
        run = 0 if t["result"] == "wrong" else run + 1
    by = {k: sum(t["result"] == k for t in counted)
          for k in ("right", "wrong", "miss", "quiet")}  # fmt: skip
    return {"tests": len(counted), "run": run, "bar": BAR, **by,
            "not_blind": len(tests) - len(counted),
            "elimination": {"tests": len(eliminated), "run": elimination_run,
                            "wrong": sum(r == "wrong" for _, r in eliminated)},
            "passages": {"kept": kept, "unknown": unknown, "short": short,
                         "kept_seconds": round(kept_s),
                         "seconds": round(total_s)},
            "wrong_names": [t for t in counted if t["result"] == "wrong"]}  # fmt: skip


def read_utterances(video_id: str) -> list[dict]:
    import json

    path = jobs.job_dir(video_id) / "utterances.json"
    return json.loads(path.read_text()) if path.exists() else []


def report(all_jobs: list[dict], path, utterances_of=None) -> str:
    t = tally(all_jobs, utterances_of)
    p = t["passages"]
    lines = [
        "# Voice matching: shadow tally",
        "",
        f"Generated {jobs.now()[:16].replace('T', ' ')} UTC by "
        "`uv run python -m ingest.interviews tally`. Regenerate; do not edit.",
        "",
        "Each voice a person confirmed in a reviewed interview is one test of the "
        f"voice matcher ({VERSION}, threshold {profiles.THRESHOLD:.2f}), which "
        "answered before the reviewer did. Automatic naming needs "
        f"{BAR} tests in a row with no wrong name "
        "(docs/adr/0001-automatic-voice-naming.md). The 14 voices used to choose "
        "the threshold (VOICES.md) are not counted.",
        "",
        "| | voices |",
        "| --- | --- |",
        f"| tests in a row with no wrong name | {t['run']} of {t['bar']} |",
        f"| tests in all | {t['tests']} |",
        f"| right: the matcher named the MP who speaks | {t['right']} |",
        f"| wrong: the matcher named someone who does not speak | {t['wrong']} |",
        f"| miss: an MP speaks, and the matcher named nobody | {t['miss']} |",
        f"| quiet: no MP speaks, and the matcher named nobody | {t['quiet']} |",
        f"| not blind (already suggested to the reviewer), not counted | "
        f"{t['not_blind']} |",
    ]
    lines += [
        "",
        "Passages of voices assigned to an MP, each checked on its own: a passage "
        "keeps the MP's name only when it ranks that MP first by itself "
        f"(passages under {MIN_PASSAGE:.0f} s cannot be checked and stay unknown).",
        "",
        "| | passages | seconds |",
        "| --- | --- | --- |",
        f"| keep the name | {p['kept']} | {p['kept_seconds']} |",
        f"| stay unknown | {p['unknown']} (of them too short: {p['short']}) | "
        f"{p['seconds'] - p['kept_seconds']} |",
    ]
    e = t["elimination"]
    lines += [
        "",
        "Elimination: beside a confirmed host, with one MP named as the guest and "
        "one other voice, that voice names the guest when the guest ranks first at "
        f"{ELIMINATION_THRESHOLD:.2f} or more. Counted on its own: "
        f"{e['run']} of {BAR} in a row with no wrong name ({e['tests']} tests, "
        f"{e['wrong']} wrong).",
    ]
    if t["wrong_names"]:
        lines += ["", "Wrong names:", ""]
        lines += [f"- `{w['video_id']}` voice {w['voice']}" for w in t["wrong_names"]]
    text = "\n".join(lines) + "\n"
    path.write_text(text)
    return text
