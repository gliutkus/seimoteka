"""Hosts: voices that recur across a show's episodes, confirmed once by a person.

A host is never chosen from a list of names (docs/adr/0001-automatic-voice-
naming.md). Every interview voice that is not an MP's is compared with the voices
of the same channel's other videos; voices that keep sounding alike across at
least MIN_EPISODES episodes are offered as a candidate. A person listens and
names the voice once. If the name is an MP's, the voices become that MP's voice
samples; otherwise they become a host's samples, kept in the local profile store
like every other voice. A host's profile only keeps the matcher from naming an
MP for a voice that is the host's; a host's words are never attributed in the
corpus.
"""

from __future__ import annotations

import re
from collections import defaultdict

from . import jobs, profiles

SIMILARITY = 0.70  # centred cosine, averaged over the models (VOICES.md)
MIN_EPISODES = 3


def interview_voices(models=profiles.CHOSEN) -> list[dict]:
    """Every embedded interview voice with its channel, with one vector per model."""
    rows = []
    for kind in ("interviews", "unreviewed"):
        root = profiles.STORE / "samples" / kind
        for folder in sorted(root.glob("*")) if root.exists() else []:
            found = profiles.read_source(kind, folder.name)
            if found is None or not all(m in found[1] for m in models):
                continue
            items, vectors = found
            job = jobs.read_job(folder.name) or {}
            for i, item in enumerate(items):
                own = {m: vectors[m][i] for m in models}
                channel = job.get("channel")
                rows.append({**item, "video_id": folder.name, "channel": channel,
                             "vectors": own})  # fmt: skip
    return rows


def host_sources() -> set[tuple[str, str]]:
    """(video, voice) pairs already confirmed as a host."""
    return {
        (s["video_id"], s["voice"])
        for s in profiles.samples("hosts", profiles.CHOSEN[0])
    }


def candidates(rows: list[dict] | None = None, models=profiles.CHOSEN) -> list[dict]:
    """Groups of voices of one channel that sound alike in MIN_EPISODES or more
    videos: not an MP's voice and not already a confirmed host."""
    import numpy as np

    rows = interview_voices(models) if rows is None else rows
    if not rows:
        return []
    means = {m: np.mean([r["vectors"][m] for r in rows], axis=0) for m in models}
    done = host_sources()
    pool = [r for r in rows if not r.get("mp_id") and r["channel"]
            and (r["video_id"], r["voice"]) not in done]  # fmt: skip
    if not pool:
        return []
    parent = list(range(len(pool)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    by_channel: dict[str, list[int]] = defaultdict(list)
    for idx, r in enumerate(pool):
        by_channel[r["channel"]].append(idx)

    for indices in by_channel.values():
        if len(indices) < 2:
            continue
        sims = sum(
            (
                mats := np.stack(
                    [profiles.unit(pool[i]["vectors"][m] - means[m]) for i in indices]
                )
            )
            @ mats.T
            for m in models
        ) / len(models)
        pairs = np.argwhere(np.triu(sims >= SIMILARITY, k=1))
        for a_pos, b_pos in pairs:
            i, j = indices[int(a_pos)], indices[int(b_pos)]
            if pool[i]["video_id"] != pool[j]["video_id"]:
                parent[root(i)] = root(j)
    groups = defaultdict(list)
    for i, r in enumerate(pool):
        groups[root(i)].append(r)
    out = []
    for members in groups.values():
        videos = {r["video_id"] for r in members}
        if len(videos) < MIN_EPISODES:
            continue
        names = sorted({r["name"] for r in members if r.get("name")})
        out.append({
            "channel": members[0]["channel"],
            "episodes": len(videos),
            "seconds": sum(r["seconds"] for r in members),
            "names": names,
            "voices": [{"video_id": r["video_id"], "voice": r["voice"],
                        "seconds": r["seconds"]} for r in members],
        })  # fmt: skip
    return sorted(out, key=lambda c: (-c["episodes"], c["channel"]))


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "host"


def confirm(candidate: dict, name: str, members: dict[str, int]) -> str:
    """A person names a recurring voice once. An MP's name makes the voices that
    MP's voice samples; any other name makes them a host's. Returns which."""
    name = " ".join(name.split())
    if not name:
        raise ValueError("a name is needed")
    mp_id = members.get(name)
    by_video = defaultdict(set)
    for v in candidate["voices"]:
        by_video[v["video_id"]].add(v["voice"])
    host_items, host_vectors = [], defaultdict(list)
    for video_id, voices in by_video.items():
        for kind in ("interviews", "unreviewed"):
            found = profiles.read_source(kind, video_id)
            if found is None:
                continue
            items, vectors = found
            for i, item in enumerate(items):
                if item["voice"] not in voices:
                    continue
                if mp_id is not None:
                    # The voice is an MP's: a confirmed sample of that MP.
                    items[i] = {**item, "mp_id": mp_id, "name": name}
                else:
                    host_items.append({"voice": item["voice"], "video_id": video_id,
                                       "seconds": item["seconds"], "name": name,
                                       "channel": candidate["channel"]})  # fmt: skip
                    for m, rows in vectors.items():
                        host_vectors[m].append(rows[i])
            if mp_id is not None:
                profiles.save_samples(kind, video_id, items, vectors)
    if mp_id is not None:
        return "mp"
    import numpy as np

    source = slug(f"{candidate['channel']}-{name}")
    old = profiles.read_source("hosts", source)
    if old is not None:
        host_items = old[0] + host_items
        for m in host_vectors:
            host_vectors[m] = list(old[1][m]) + host_vectors[m]
    arrays = {m: np.array(v) for m, v in host_vectors.items()}
    profiles.save_samples("hosts", source, host_items, arrays)
    return "host"


def recurring_matches(video_id: str) -> dict[str, tuple[str, float]]:
    """Suggest recurring named speakers from other confirmed interviews only.

    This comparison is for assisted review. It never changes the blind matcher
    or enrols anyone in the permanent host store.
    """
    if not profiles.has_samples("unreviewed", video_id):
        return {}
    import numpy as np

    source = profiles.read_source("unreviewed", video_id)
    if not source:
        return {}
    items, vectors = source
    scores = defaultdict(list)
    for model in profiles.CHOSEN:
        if model not in vectors:
            return {}
        others = [
            x for x in profiles.samples("interviews", model) if x["source"] != video_id
        ]
        if not others:
            return {}
        mean = np.mean([x["vector"] for x in others], axis=0)
        groups = defaultdict(list)
        for sample in others:
            if sample.get("name") and sample.get("mp_id") is None:
                groups[sample["name"]].append(sample)
        for name, group in groups.items():
            if len({x["source"] for x in group}) < MIN_EPISODES:
                continue
            reference = profiles.unit(
                np.mean([profiles.unit(x["vector"] - mean) for x in group], axis=0)
            )
            scores[name].append(profiles.unit(vectors[model] - mean) @ reference)
    best = {}
    for name, values in scores.items():
        if len(values) != len(profiles.CHOSEN):
            continue
        for item, score in zip(items, np.mean(values, axis=0), strict=True):
            voice = item["voice"]
            if score >= SIMILARITY and (voice not in best or score > best[voice][1]):
                best[voice] = (name, float(score))
    return best
