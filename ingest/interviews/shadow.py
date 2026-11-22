"""Shadow mode: the voice matcher answers first, and shows its answer only after
the reviewer has chosen (docs/adr/0001-automatic-voice-naming.md).

After the voices are separated, each voice with at least MIN_VOICE seconds is
embedded and scored against every MP's voice profile. The job records, per voice,
the three best MPs with their scores and the matcher's pick: the best MP when
its score reaches THRESHOLD, otherwise nobody. Only these scores go into
job.json; the voices' vectors go to the local profile store, as unreviewed
samples, and become voice samples only once a person confirms who speaks.

The review page shows nothing of this until the reviewer submits. When the
matcher named a different MP than the reviewer, the page asks for another listen
before loading. Every confirmed voice is then a test: the matcher's pick against
the person who speaks.
"""

from __future__ import annotations

from collections import defaultdict

from . import jobs, profiles

VERSION = "+".join(profiles.CHOSEN)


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
    record = {}
    if long_enough:
        order = sorted(long_enough)
        vectors = profiles.embed_groups(
            profiles.Wav(wav_path), [long_enough[v] for v in order]
        )
        items = [{"voice": v, "seconds": round(sum(e - s for s, e in spans[v]))}
                 for v in order]  # fmt: skip
        profiles.save_samples("unreviewed", vid, items, vectors)
        matcher = matcher or profiles.Matcher(exclude=vid)
        for voice, scores in zip(order, matcher.scores(vectors), strict=True):
            best = scores[0]
            record[voice] = {
                "top": [[m, round(float(s), 3)] for s, m in scores[:3]],
                "pick": best[1] if best[0] >= profiles.THRESHOLD else None,
            }
    for voice in spans:
        record.setdefault(voice, {"top": [], "pick": None, "short": True})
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
        },
    )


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
        pick = row.get("pick")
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
    MP, and the matcher named nobody)."""
    shadow = current(job) or job.get("shadow")
    if not shadow:
        return {}
    assignment = job.get("assignment") or {}
    out = {}
    for voice, row in shadow["voices"].items():
        truth = reviewer_mp(job, assignment.get(voice))
        pick = row.get("pick")
        if pick is not None:
            out[voice] = "right" if pick == truth else "wrong"
        else:
            out[voice] = "miss" if truth is not None else "quiet"
    return out


# --- The tally --------------------------------------------------------------

BAR = 300  # tests in a row with no wrong name before automatic naming (ADR 0001)


def tally(all_jobs: list[dict]) -> dict:
    """Every confirmed voice the matcher answered for, in the order the voices
    were reviewed. A wrong name resets the run towards BAR."""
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
    counted = [t for t in tests if t["blind"]]
    run = 0
    for t in counted:
        run = 0 if t["result"] == "wrong" else run + 1
    by = {k: sum(t["result"] == k for t in counted)
          for k in ("right", "wrong", "miss", "quiet")}  # fmt: skip
    return {"tests": len(counted), "run": run, "bar": BAR, **by,
            "not_blind": len(tests) - len(counted),
            "wrong_names": [t for t in counted if t["result"] == "wrong"]}  # fmt: skip


def report(all_jobs: list[dict], path) -> str:
    t = tally(all_jobs)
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
    if t["wrong_names"]:
        lines += ["", "Wrong names:", ""]
        lines += [f"- `{w['video_id']}` voice {w['voice']}" for w in t["wrong_names"]]
    text = "\n".join(lines) + "\n"
    path.write_text(text)
    return text
