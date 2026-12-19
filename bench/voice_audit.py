"""Read-only replay of blind interview decisions. Run locally with the ASR group.

python -m bench.voice_audit
Only aggregate metrics leave memory. No names, recordings or vectors are written.
"""

from collections import Counter

import numpy as np

from ingest.interviews import jobs, profiles, shadow


def audit():
    tests = []
    archive = {}
    for job in jobs.all_jobs():
        if job["state"] != "loaded":
            continue
        record = shadow.current(job)
        if not record:
            archive[job["video_id"]] = job.get("reviewed_at")
            continue
        if not record.get("blind") or not record.get("first_answer"):
            continue
        if record["at"] > record["first_answer_at"]:
            raise ValueError("Prediction came after review")
        tests.append(job)
    if not tests:
        raise ValueError("No blind reviews with first answers found")

    models = profiles.CHOSEN
    sitting = {m: profiles.samples("sittings", m) for m in models}
    # Freeze centring to earlier interviews. Never use a tested episode,
    # even to centre another test. Host overrides and guest lists are off.
    cut = min(j["shadow"]["at"] for j in tests)
    archive = {v for v, at in archive.items() if at and at < cut}
    calibration = {}
    for model in models:
        calibration[model] = [
            x for x in profiles.samples("interviews", model) if x["source"] in archive
        ]
    older = {x["source"] for x in calibration[models[0]]}
    if not all(calibration.values()):
        raise ValueError("No earlier calibration interviews")
    known = {x.get("mp_id") for samples in calibration.values() for x in samples}

    def references(omit=None):
        tables = {}
        for model in models:
            _, tables[model] = profiles.profiles(
                [x for x in sitting[model] if x["mp_id"] != omit]
            )
        ids = sorted(set.intersection(*(set(t) for t in tables.values())))
        return ids, {m: np.stack([tables[m][i] for i in ids]) for m in models}

    ids, refs = references()
    means = {m: np.mean([x["vector"] for x in calibration[m]], axis=0) for m in models}
    counts = Counter()
    speakers, unseen = set(), set()
    correct, negatives, controls = [], [], []
    for job in tests:
        record = job["shadow"]
        answers = record["first_answer"]
        for voice, row in record["voices"].items():
            if row.get("short"):
                counts["excluded_short"] += 1
                continue
            truth, pick = answers[voice], row["pick"]
            counts[
                "original_" + ("miss" if truth else "quiet")
                if pick is None
                else "original_right"
                if pick == truth
                else "original_wrong"
            ] += 1
        items, vectors = profiles.read_source("interviews", job["video_id"])
        for n, item in enumerate(items):
            voice = item["voice"]
            truth = answers[voice]
            if truth != item["mp_id"] or record["voices"][voice].get("short"):
                raise ValueError("Stored sample inconsistent with blind review")
            raw = np.mean(
                [refs[m] @ profiles.unit(vectors[m][n]) for m in models], axis=0
            )
            raw_pick = ids[raw.argmax()] if raw.max() >= profiles.THRESHOLD else None
            if raw_pick is None:
                counts["raw_miss" if truth else "raw_quiet"] += 1
            else:
                counts["raw_right" if raw_pick == truth else "raw_wrong"] += 1
            query = {m: profiles.unit(vectors[m][n] - means[m]) for m in models}
            scores = np.mean([refs[m] @ query[m] for m in models], axis=0)
            best = int(scores.argmax())
            pick = ids[best] if scores[best] >= profiles.THRESHOLD else None
            if truth is None:
                negatives.append(scores[best])
                counts["false_name" if pick else "quiet"] += 1
                continue
            speakers.add(truth)
            if truth not in known:
                unseen.add(truth)
                counts["new_mp_tests"] += 1
                counts["new_mp_correct"] += int(pick == truth)
            if pick == truth:
                counts["right"] += 1
                correct.append(scores[best])
            else:
                counts["miss" if pick is None else "wrong"] += 1
            # Rebuild the sitting mean too, excluding every sample for this MP.
            _, other = references(truth)
            controls.append(
                np.mean([other[m] @ query[m] for m in models], axis=0).max()
            )

    print(
        f"{len(tests)} blind episodes, {len(older)} calibration episodes, "
        f"{len(ids)} profiles"
    )
    print(f"{len(speakers)} distinct MPs, {len(unseen)} unseen in calibration")
    print(dict(counts))
    print("Fixed threshold:", profiles.THRESHOLD)
    print("Lowest correct score:", min(correct, default=None))
    print("Highest non-MP score:", max(negatives, default=None))
    print(
        "True profile removed:",
        sum(float(x) >= profiles.THRESHOLD for x in controls),
        "wrong names out of",
        len(controls),
        "highest score",
        max(controls, default=None),
    )


if __name__ == "__main__":
    audit()
