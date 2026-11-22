"""Experiment: how well does a voice recognise the same MP in an interview?

Not part of the app. Voice samples from Seimas sittings are made by
ingest.interviews.sittings and kept in the profile store
(ingest.interviews.profiles), outside the repository. This script embeds the
voices people confirmed in reviewed interviews into the same store, then compares
the speaker models: each MP's speech in one sitting against profiles from the
other sittings, and the confirmed interview voices against the sitting profiles.
The numbers are in VOICES.md. From files/:

    uv run --group youtube --group asr python -m ingest.interviews.sittings \
        run --sittings 12
    uv run --group youtube --group asr --group bench python -m bench.voices interviews
    uv run --group bench --group asr python -m bench.voices report [--model NAME]
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict

import numpy as np

from ingest import interviews
from ingest.interviews import profiles, sittings

MODELS = profiles.SPEAKER_MODELS
INTERVIEW_SECONDS = 180.0  # at most this much of each interview voice
MIN_VOICE = 20.0  # seconds a voice needs in an interview before it is tested


def interview_voices(models=tuple(MODELS)) -> None:
    """Embed each reviewed interview voice with at least MIN_VOICE seconds."""
    for job in interviews.all_jobs():
        if job.get("state") != "loaded" or not job.get("assignment"):
            continue
        vid = job["video_id"]
        if profiles.has_samples("interviews", vid):
            continue
        utterances = json.loads(
            (interviews.job_dir(vid) / "utterances.json").read_text()
        )
        spans = defaultdict(list)
        for u in utterances:
            if u.get("voice") is not None:
                spans[str(u["voice"])].append((u["start"], u["end"]))
        folder = sittings.ROOT / "interviews" / vid
        try:
            wav = sittings.fetch_wav(vid, folder)
        except Exception as exc:  # one attempt per video; never retried in a loop
            print(f"{vid}: audio not downloaded ({exc}); skipped", flush=True)
            continue
        items, groups = [], []
        for voice, parts in spans.items():
            total = sum(e - s for s, e in parts)
            chosen = profiles.pieces(sorted(parts), INTERVIEW_SECONDS)
            if total < MIN_VOICE or not chosen:
                continue
            who = job["assignment"].get(voice)
            person = job["participants"][who] if who is not None else None
            items.append({"voice": voice, "seconds": round(total),
                          "mp_id": person and person.get("mp_id"),
                          "name": person and person.get("name")})  # fmt: skip
            groups.append(chosen)
        vectors = profiles.embed_groups(profiles.Wav(wav), groups, models)
        profiles.save_samples("interviews", vid, items, vectors)
        wav.unlink()
        print(f"{vid}: {len(items)} voices embedded; audio deleted", flush=True)


# --- Measuring --------------------------------------------------------------


def load(kind: str, model: str) -> list[dict]:
    return profiles.samples(kind, model)


def unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def profile_table(items: list[dict], mean) -> dict[int, np.ndarray]:
    """MP id -> unit mean of that MP's centred vectors, weighted by seconds."""
    acc = defaultdict(lambda: 0)
    for it in items:
        acc[it["mp_id"]] = acc[it["mp_id"]] + unit(it["vector"] - mean) * it["seconds"]
    return {m: unit(v) for m, v in acc.items()}


class Scorer:
    """Scores test vectors against MP references: S-norm of centred cosine.

    References are sitting profiles (sitting items not from `exclude_sitting`)
    and, with `refs`, confirmed interview voices. `test_mean` centres the test
    side; `cohort` is the test-side cohort for the references' statistics."""

    def __init__(self, sittings, exclude_sitting, refs, test_mean, cohort, snorm):
        kept = [s for s in sittings if s["source"] != exclude_sitting]
        self.sit_mean = np.mean([s["vector"] for s in kept], axis=0)
        profiles = profile_table(kept, self.sit_mean)
        self.ids = list(profiles) + [r["mp_id"] for r in refs]
        self.refs = np.array(
            list(profiles.values()) + [unit(r["vector"] - test_mean) for r in refs]
        )
        self.profiles = np.array(list(profiles.values()))
        self.test_mean = test_mean
        self.snorm = snorm
        c = unit(np.array(cohort) - test_mean) @ self.refs.T  # cohort x refs
        self.mu, self.sd = c.mean(axis=0), c.std(axis=0)

    def __call__(self, vec) -> list[tuple[float, int]]:
        e = unit(vec - self.test_mean)
        s = self.refs @ e
        if self.snorm:
            c = self.profiles @ e
            s = 0.5 * ((s - c.mean()) / c.std() + (s - self.mu) / self.sd)
        best: dict[int, float] = {}
        for m, v in zip(self.ids, s, strict=True):
            best[m] = max(best.get(m, -1e9), float(v))
        return sorted(((v, m) for m, v in best.items()), reverse=True)


def summarise(rows: list[dict]) -> dict:
    """Top-1/top-3 among enrolled MP voices, and the best threshold with no wrong
    MP suggestion: how many right, and how many other voices it flags."""
    mp = [r for r in rows if r["own"] is not None]
    rest = [r for r in rows if r["own"] is None]
    out = {"n": len(mp), "top1": sum(r["top"][1] == r["mp_id"] for r in mp),
           "top3": sum(r["rank"] <= 3 for r in mp)}  # fmt: skip
    wrong = [r["top"][0] for r in mp if r["top"][1] != r["mp_id"]]
    right = [r["top"][0] for r in mp if r["top"][1] == r["mp_id"]]
    # Above the best wrong suggestion; with none, at the weakest right one.
    t = max(wrong) + 1e-9 if wrong else min(right, default=0.0)
    out["safe_threshold"] = t
    out["safe_right"] = sum(r["top"][0] >= t and r["top"][1] == r["mp_id"] for r in mp)
    out["safe_flagged"] = sum(r["top"][0] >= t for r in rest)
    out["others"] = len(rest)
    return out


def rank_rows(tests, score) -> list[dict]:
    rows = []
    for v in tests:
        scores = score(v)
        ids = [m for _, m in scores]
        own = scores[ids.index(v["mp_id"])][0] if v["mp_id"] in ids else None
        rows.append(
            {
                **v,
                "top": scores[0],
                "own": own,
                "all": scores,
                "rank": ids.index(v["mp_id"]) + 1 if own is not None else None,
            }
        )
    return rows


def cross_sitting(sittings: list[dict], snorm: bool) -> dict:
    """Each MP's speech in one sitting against profiles from the other sittings."""
    counts = Counter(s["mp_id"] for s in sittings)
    rows = []
    for src in sorted({s["source"] for s in sittings}):
        tests = [s for s in sittings if s["source"] == src and counts[s["mp_id"]] > 1]
        if not tests:
            continue
        cohort = [s["vector"] for s in sittings if s["source"] != src]
        scorer = Scorer(sittings, src, [], np.mean(cohort, axis=0), cohort, snorm)
        rows += rank_rows(tests, lambda v, sc=scorer: sc(v["vector"]))
    return summarise(rows)


def interview_test(sittings, voices, snorm: bool, with_refs: bool) -> list[dict]:
    rows = []
    for vid in sorted({v["source"] for v in voices}):
        others = [v for v in voices if v["source"] != vid]
        refs = [v for v in others if v["mp_id"]] if with_refs else []
        mean = np.mean([v["vector"] for v in others], axis=0)
        scorer = Scorer(sittings, None, refs, mean, [v["vector"] for v in others],
                        snorm)  # fmt: skip
        tests = [v for v in voices if v["source"] == vid]
        rows += rank_rows(tests, lambda v, sc=scorer: sc(v["vector"]))
    return rows


def fused(per_model: dict[str, list[dict]]) -> list[dict]:
    """The mean of the models' S-norm scores, per voice and MP."""
    first = next(iter(per_model.values()))
    out = []
    for i, row in enumerate(first):
        total = defaultdict(float)
        for rows in per_model.values():
            for s, m in rows[i]["all"]:
                total[m] += s / len(per_model)
        scores = sorted(((s, m) for m, s in total.items()), reverse=True)
        ids = [m for _, m in scores]
        own = scores[ids.index(row["mp_id"])][0] if row["mp_id"] in ids else None
        out.append(
            {
                **row,
                "top": scores[0],
                "own": own,
                "rank": ids.index(row["mp_id"]) + 1 if own is not None else None,
            }
        )
    return out


def report(detail: str | None) -> None:
    names = {}
    store = profiles.STORE / "samples"
    sitting_count = len(list((store / "sittings").glob("*/vectors.npz")))
    interview_count = len(list((store / "interviews").glob("*/vectors.npz")))
    print(f"{sitting_count} sittings, {interview_count} interviews embedded\n")
    print("model           | sittings: top-1 S-norm | interviews: top-1 / top-3, "
          "right at no wrong MP, other voices flagged there")  # fmt: skip
    keep = {}
    for model in MODELS:
        sittings = load("sittings", model)
        voices = load("interviews", model)
        if not sittings or not voices:
            continue
        names.update({s["mp_id"]: s["name"] for s in sittings})
        cs = cross_sitting(sittings, snorm=True)
        line = f"{model:<15} | {cs['top1']:>3}/{cs['n']:<3}"
        for snorm, refs, label in ((False, False, "cos"), (True, False, "snorm"),
                                   (True, True, "+refs")):  # fmt: skip
            rows = interview_test(sittings, voices, snorm, refs)
            if snorm and refs:
                keep[model] = rows
            s = summarise(rows)
            line += (f" | {label} {s['top1']}/{s['n']} {s['top3']}/{s['n']} "
                     f"{s['safe_right']} "
                     f"{s['safe_flagged']}/{s['others']}")  # fmt: skip
            if model == detail and label == "+refs":
                show(rows, names)
        print(line)
    if len(keep) > 1:
        s = summarise(fused(keep))
        print(f"{'fusion':<15} |         | +refs {s['top1']}/{s['n']} "
              f"{s['top3']}/{s['n']} {s['safe_right']} "
              f"{s['safe_flagged']}/{s['others']}")  # fmt: skip
        if detail == "fusion":
            show(fused(keep), names)


def show(rows, names) -> None:
    for r in rows:
        who = r["name"] or "unassigned"
        top = names.get(r["top"][1], str(r["top"][1]))
        own = f"own {r['own']:.2f} rank {r['rank']}" if r["own"] is not None else ""
        print(f"    {r['source']} v{r['voice']:>2} {r['seconds']:>5}s {who:<22} "
              f"top {r['top'][0]:5.2f} {top[:22]:<22} {own}")  # fmt: skip


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("interviews")
    r = sub.add_parser("report")
    r.add_argument("--model")
    args = p.parse_args(argv)
    if args.command == "interviews":
        interview_voices()
    else:
        report(args.model)


if __name__ == "__main__":
    main()
