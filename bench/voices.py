"""Experiment: can a voice from a Seimas sitting recognise the same MP in an interview?

Not part of the app and never loaded into the database. A voice profile is built
for every MP who speaks in a sitting, from that sitting's own recording on the
Seimas channel, labelled by the stenogram: the stenogram says who speaks in which
order, Whisper says when each word was said, and the two are aligned in order.
The profiles are then compared with the voices people already assigned in the
reviewed interviews. A match would only ever be a suggestion on the review page.

Everything stays under data/youtube/voices/ (gitignored). Audio is deleted once
its embeddings are computed. From files/:

    uv run --group youtube --group asr python -m bench.voices sitting VIDEO_ID DOC_ID
    uv run --group youtube --group asr python -m bench.voices interviews
    uv run --group youtube --group asr python -m bench.voices report
"""

from __future__ import annotations

import argparse
import bisect
import fcntl
import json
import re
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import psycopg

from ingest import interviews, youtube, youtube_asr
from ingest.db import DATABASE_URL

ROOT = youtube.ROOT / "voices"
SR = interviews.SAMPLE_RATE
PIECE = 10.0  # seconds of audio per embedding
MIN_PIECE = 3.0
EDGE = 1.0  # seconds trimmed from each end of an aligned turn
MIN_TURN = 5.0  # seconds a turn needs before it is used
ANCHOR = 3  # words in an n-gram that anchors the stenogram to the transcript
MIN_DENSITY = 0.15  # anchored words per stenogram word for a turn to count
INTERVIEW_SECONDS = 180.0  # at most this much of each interview voice is embedded
MIN_VOICE = 20.0  # seconds a voice needs in an interview before it is tested

TOKEN = re.compile(r"[^\W_]+")
HEADING = re.compile(r"^[A-ZĄČĘĖĮŠŲŪŽ. -]{2,60}(?:\([^)]*\))?\.\s*")
ASIDE = re.compile(r"\([^)]*\)")


def tokens(text: str) -> list[str]:
    return [t.lower() for t in TOKEN.findall(text)]


@contextmanager
def harvest_lock():
    """Downloads never overlap a YouTube harvest or an interview job."""
    path = youtube.ROOT / "harvest.lock"
    with path.open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def fetch_wav(video_id: str, folder: Path) -> Path:
    wav = folder / "audio.wav"
    if wav.exists():
        return wav
    folder.mkdir(parents=True, exist_ok=True)
    with harvest_lock():
        interviews.MAX_AUDIO_BYTES = 600 * 1024**2  # a sitting runs for hours
        source = interviews.download_audio(interviews.watch_url(video_id), folder)
    interviews.to_wav(source, wav)
    source.unlink()
    return wav


def transcribe(wav: Path, folder: Path) -> list[dict]:
    """Timed words, from the harvest's pinned Whisper model."""
    out = folder / "words.json"
    if out.exists():
        return json.loads(out.read_text())
    import os

    os.environ.setdefault("HF_HOME", str(youtube.ROOT / "models"))
    import mlx_whisper
    from huggingface_hub import snapshot_download

    model = snapshot_download(
        youtube_asr.MODEL_REPO,
        revision=youtube_asr.MODEL_REVISION,
        allow_patterns=["config.json", "*.safetensors", "*.npz"],
    )
    result = mlx_whisper.transcribe(
        str(wav),
        path_or_hf_repo=model,
        language="lt",
        verbose=False,
        condition_on_previous_text=False,
        word_timestamps=True,
        hallucination_silence_threshold=2.0,
    )
    words = [
        {"w": t, "start": float(w["start"]), "end": float(w["end"])}
        for s in result["segments"]
        for w in s.get("words") or []
        for t in tokens(w["word"])[:1]
    ]
    out.write_text(json.dumps(words, ensure_ascii=False))
    return words


def stenogram_turns(doc_id: int) -> list[dict]:
    """Speaker turns in order; consecutive chunks of one speaker are one turn."""
    with psycopg.connect(DATABASE_URL) as conn:
        rows = conn.execute(
            "SELECT speaker_name, speaker_mp_id, content FROM chunks "
            "WHERE document_id = %s ORDER BY ordinal",
            (doc_id,),
        ).fetchall()
    turns: list[dict] = []
    for name, mp_id, content in rows:
        text = ASIDE.sub(" ", HEADING.sub("", content, count=1))
        if turns and turns[-1]["name"] == name:
            turns[-1]["tokens"] += tokens(text)
        else:
            turns.append({"name": name, "mp_id": mp_id, "tokens": tokens(text)})
    return turns


def align(turns: list[dict], words: list[dict]) -> list[dict]:
    """Each turn's time span, from n-grams found exactly once in both texts and
    kept only where they run in the same order (a longest increasing subsequence)."""
    steno = [(t, i) for i, turn in enumerate(turns) for t in turn["tokens"]]
    heard = [w["w"] for w in words]

    def grams(seq):
        found = defaultdict(list)
        for k in range(len(seq) - ANCHOR + 1):
            found[tuple(seq[k : k + ANCHOR])].append(k)
        return {g: p[0] for g, p in found.items() if len(p) == 1}

    a = grams([t for t, _ in steno])
    b = grams(heard)
    pairs = sorted((a[g], b[g]) for g in a.keys() & b.keys())
    # Longest increasing subsequence over the transcript position.
    tails, back, prev = [], [], [-1] * len(pairs)
    for n, (_, y) in enumerate(pairs):
        k = bisect.bisect_left(tails, y)
        if k:
            prev[n] = back[k - 1]
        if k == len(tails):
            tails.append(y)
            back.append(n)
        else:
            tails[k], back[k] = y, n
    chain, n = [], back[-1] if back else -1
    while n != -1:
        chain.append(pairs[n])
        n = prev[n]
    chain.reverse()

    by_turn = defaultdict(list)
    for x, y in chain:
        by_turn[steno[x][1]].append(y)
    spans = []
    for i, turn in enumerate(turns):
        ys = by_turn.get(i, [])
        size = len(turn["tokens"])
        if not ys or len(ys) * ANCHOR / max(size, 1) < MIN_DENSITY:
            continue
        start = words[min(ys)]["start"] + EDGE
        end = words[min(max(ys) + ANCHOR - 1, len(words) - 1)]["end"] - EDGE
        if end - start < MIN_TURN or size / (end - start) > 5:
            continue
        spans.append({**turn, "start": start, "end": end, "anchors": len(ys)})
        del spans[-1]["tokens"]
    return spans


def extractor():
    import sherpa_onnx

    model = interviews.ensure_models()["embedding"]
    config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
        model=str(model), num_threads=interviews.THREADS
    )
    return sherpa_onnx.SpeakerEmbeddingExtractor(config)


def embed(ex, audio: np.ndarray, spans: list[tuple[float, float]]) -> np.ndarray:
    """One unit vector for the spans: the mean of their PIECE-second pieces."""
    vectors = []
    for start, end in spans:
        t = start
        while end - t >= MIN_PIECE:
            piece = audio[int(t * SR) : int(min(t + PIECE, end) * SR)]
            stream = ex.create_stream()
            stream.accept_waveform(SR, piece)
            stream.input_finished()
            v = np.array(ex.compute(stream))
            vectors.append(v / np.linalg.norm(v))
            t += PIECE
    if not vectors:
        return None
    mean = np.mean(vectors, axis=0)
    return mean / np.linalg.norm(mean)


def sitting(video_id: str, doc_id: int) -> None:
    folder = ROOT / "sittings" / video_id
    wav = fetch_wav(video_id, folder)
    words = transcribe(wav, folder)
    turns = stenogram_turns(doc_id)
    spans = align(turns, words)
    audio = interviews.read_wav(wav)
    ex = extractor()
    kept = []
    for s in spans:
        if s["mp_id"] is None:
            continue
        v = embed(ex, audio, [(s["start"], s["end"])])
        if v is not None:
            kept.append({**s, "vector": v.tolist()})
    (folder / "turns.json").write_text(
        json.dumps({"video_id": video_id, "doc_id": doc_id, "turns": kept},
                   ensure_ascii=False)
    )  # fmt: skip
    wav.unlink()
    seconds = sum(s["end"] - s["start"] for s in kept)
    print(
        f"{video_id}: {len(turns)} stenogram turns, {len(spans)} aligned, "
        f"{len(kept)} MP turns embedded ({seconds / 60:.0f} min), "
        f"{len({s['mp_id'] for s in kept})} MPs; audio deleted"
    )


def interview_voices() -> None:
    """Embed each reviewed interview voice with at least MIN_VOICE seconds."""
    ex = None
    for job in interviews.all_jobs():
        if job.get("state") != "loaded" or not job.get("assignment"):
            continue
        vid = job["video_id"]
        out = ROOT / "interviews" / f"{vid}.json"
        if out.exists():
            continue
        utterances = json.loads(
            (interviews.job_dir(vid) / "utterances.json").read_text()
        )
        spans = defaultdict(list)
        for u in utterances:
            if u.get("voice") is not None:
                spans[str(u["voice"])].append((u["start"], u["end"]))
        folder = ROOT / "interviews" / vid
        try:
            wav = fetch_wav(vid, folder)
        except Exception as exc:  # one attempt per video; never retried in a loop
            print(f"{vid}: audio not downloaded ({exc}); skipped", flush=True)
            continue
        audio = interviews.read_wav(wav)
        ex = ex or extractor()
        voices = []
        for voice, parts in spans.items():
            total = sum(e - s for s, e in parts)
            if total < MIN_VOICE:
                continue
            chosen, used = [], 0.0
            for s, e in sorted(parts, key=lambda p: p[0] - p[1]):  # longest first
                if used >= INTERVIEW_SECONDS:
                    break
                chosen.append((s, e))
                used += e - s
            who = job["assignment"].get(voice)
            person = job["participants"][who] if who is not None else None
            v = embed(ex, audio, chosen)
            if v is not None:
                voices.append({
                    "voice": voice, "seconds": round(total),
                    "mp_id": person and person.get("mp_id"),
                    "name": person and person.get("name"),
                    "vector": v.tolist(),
                })  # fmt: skip
        out.write_text(json.dumps({"video_id": vid, "title": job.get("title"),
                                   "voices": voices}, ensure_ascii=False))  # fmt: skip
        wav.unlink()
        folder.rmdir()
        print(f"{vid}: {len(voices)} voices embedded; audio deleted", flush=True)


def load_turns() -> list[dict]:
    turns = []
    for f in sorted((ROOT / "sittings").glob("*/turns.json")):
        data = json.loads(f.read_text())
        for t in data["turns"]:
            turns.append({**t, "video_id": data["video_id"],
                          "vector": np.array(t["vector"])})  # fmt: skip
    return turns


def profiles(turns: list[dict], skip=None) -> dict[int, tuple[str, np.ndarray]]:
    """MP id -> (name, unit mean of that MP's turn vectors, weighted by length)."""
    acc = defaultdict(lambda: [None, 0.0, ""])
    for t in turns:
        if t is skip:
            continue
        w = t["end"] - t["start"]
        a = acc[t["mp_id"]]
        a[0] = t["vector"] * w if a[0] is None else a[0] + t["vector"] * w
        a[1] += w
        a[2] = t["name"]
    return {m: (a[2], a[0] / np.linalg.norm(a[0])) for m, a in acc.items()}


def load_voices() -> list[dict]:
    """Every embedded interview voice. kind: mp (assigned to an MP), other
    (assigned to a named non-MP such as a host) or unassigned (nobody named it;
    it may still be an MP, so it is no ground truth either way)."""
    voices = []
    for f in sorted((ROOT / "interviews").glob("*.json")):
        data = json.loads(f.read_text())
        for v in data["voices"]:
            kind = "mp" if v["mp_id"] else "other" if v["name"] else "unassigned"
            voices.append({**v, "video_id": data["video_id"], "kind": kind,
                           "vector": np.array(v["vector"])})  # fmt: skip
    return voices


def unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v)


def scorer(turns, voices, video_id, *, centred, snorm, interviews):
    """Score function for the voices of one test video: (vector) -> ranked
    [(score, MP id)]. References are each MP's sitting profile and, with
    `interviews`, the MP voices people confirmed in other videos. Nothing from
    the test video is used, not even for the means or the cohort."""
    others = [v for v in voices if v["video_id"] != video_id]
    sit_mean = np.mean([t["vector"] for t in turns], axis=0) if centred else 0
    int_mean = np.mean([v["vector"] for v in others], axis=0) if centred else 0
    sit = [{**t, "vector": unit(t["vector"] - sit_mean)} for t in turns]
    refs = [(m, p, "sitting") for m, (_, p) in profiles(sit).items()]
    if interviews:
        refs += [(v["mp_id"], unit(v["vector"] - int_mean), "interview")
                 for v in others if v["kind"] == "mp"]  # fmt: skip
    cohort_int = np.array([unit(v["vector"] - int_mean) for v in others])
    cohort_sit = np.array([p for _, p, kind in refs if kind == "sitting"])
    ref_stats = []
    for _, r, _ in refs:
        s = cohort_int @ r
        ref_stats.append((s.mean(), s.std()))

    def score(vec):
        e = unit(vec - int_mean)
        raw = np.array([float(r @ e) for _, r, _ in refs])
        if snorm:
            c = cohort_sit @ e
            mu_e, sd_e = c.mean(), c.std()
            mu_r, sd_r = np.array(ref_stats).T
            raw = 0.5 * ((raw - mu_e) / sd_e + (raw - mu_r) / sd_r)
        best: dict[int, float] = {}
        for (m, _, _), s in zip(refs, raw, strict=True):
            best[m] = max(best.get(m, -1e9), float(s))
        return sorted(((s, m) for m, s in best.items()), reverse=True)

    return score


def score_voices(label, turns, voices, thresholds, **options) -> None:
    names = {t["mp_id"]: t["name"] for t in turns}
    names.update({v["mp_id"]: v["name"] for v in voices if v["mp_id"]})
    rows = []
    for vid in sorted({v["video_id"] for v in voices}):
        score = scorer(turns, voices, vid, **options)
        for v in (v for v in voices if v["video_id"] == vid):
            scores = score(v["vector"])
            ranks = [m for _, m in scores]
            own = next((s for s, m in scores if m == v["mp_id"]), None)
            rows.append({**v, "top": scores[0], "own": own,
                         "rank": ranks.index(v["mp_id"]) + 1 if own is not None
                         else None,
                         "impostor": next(s for s, m in scores if m != v["mp_id"]),
                         "gallery": len(scores)})  # fmt: skip
    mp = [r for r in rows if r["kind"] == "mp" and r["own"] is not None]
    unenrolled = [r for r in rows if r["kind"] == "mp" and r["own"] is None]
    print(f"\n== {label} (gallery {rows[0]['gallery']} MPs) ==")
    for r in rows:
        who = r["name"] or "unassigned"
        top = names.get(r["top"][1], "?")
        own = f"own {r['own']:.2f} rank {r['rank']}" if r["own"] is not None else ""
        print(f"  {r['video_id']} v{r['voice']:>2} {r['seconds']:>5}s {who:<20} "
              f"top {r['top'][0]:5.2f} {top[:20]:<20} {own}")  # fmt: skip
    top1 = sum(r["top"][1] == r["mp_id"] for r in mp)
    top3 = sum(r["rank"] <= 3 for r in mp)
    print(f"  enrolled MP voices {len(mp)} (+{len(unenrolled)} not enrolled): "
          f"top-1 {top1}, top-3 {top3}")  # fmt: skip
    if mp:
        print(f"  own score median {np.median([r['own'] for r in mp]):.2f} "
              f"min {min(r['own'] for r in mp):.2f}; best other MP median "
              f"{np.median([r['impostor'] for r in mp]):.2f} "
              f"max {max(r['impostor'] for r in mp):.2f}")  # fmt: skip
    rest = [r for r in rows if r not in mp]
    for t in thresholds:
        right = sum(r["top"][0] >= t and r["top"][1] == r["mp_id"] for r in mp)
        wrong = sum(r["top"][0] >= t and r["top"][1] != r["mp_id"] for r in mp)
        named = [r for r in rest if r["kind"] != "unassigned"]
        unas = [r for r in rest if r["kind"] == "unassigned"]
        print(f"  >= {t}: right {right}/{len(mp)}, wrong MP {wrong}; "
              f"named non-MP or unenrolled MP flagged "
              f"{sum(r['top'][0] >= t for r in named)}/{len(named)}; unassigned "
              f"flagged {sum(r['top'][0] >= t for r in unas)}/{len(unas)}")  # fmt: skip


def report() -> None:
    turns = load_turns()
    mps = Counter(t["mp_id"] for t in turns)
    print(f"{len(turns)} sitting turns, {len(mps)} MPs, "
          f"{sum(t['end'] - t['start'] for t in turns) / 60:.0f} min")  # fmt: skip

    # 1. Within the sittings: does a turn match its own MP, the turn left out?
    hits, same, other, tested = 0, [], [], 0
    for t in turns:
        if mps[t["mp_id"]] < 2:
            continue
        ps = profiles(turns, skip=t)
        scores = {m: float(v @ t["vector"]) for m, (_, v) in ps.items()}
        tested += 1
        hits += max(scores, key=scores.get) == t["mp_id"]
        same.append(scores[t["mp_id"]])
        other += [s for m, s in scores.items() if m != t["mp_id"]]
    if tested:
        print(f"\nSitting turns, leave one out: {hits}/{tested} matched their own "
              f"MP; same MP median {np.median(same):.2f}, other MPs median "
              f"{np.median(other):.2f}, max {max(other):.2f}")  # fmt: skip

    voices = load_voices()
    if len({v["video_id"] for v in voices}) < 2:
        return
    cos = (0.5, 0.6, 0.7, 0.8)
    z = (1.5, 2.0, 2.5, 3.0, 3.5)
    for label, thresholds, options in (
        ("A. raw cosine, sitting profiles", cos,
         dict(centred=False, snorm=False, interviews=False)),
        ("B. centred cosine, sitting profiles", cos,
         dict(centred=True, snorm=False, interviews=False)),
        ("C. centred + S-norm, sitting profiles", z,
         dict(centred=True, snorm=True, interviews=False)),
        ("D. centred + S-norm, sitting profiles + other interviews", z,
         dict(centred=True, snorm=True, interviews=True)),
    ):  # fmt: skip
        score_voices(label, turns, voices, thresholds, **options)

    # Within one video: voices a person gave to the same person, against pairs
    # of voices given to different people (raw cosine).
    same, diff = [], []
    by_video = defaultdict(list)
    for v in voices:
        if v["kind"] != "unassigned":
            by_video[v["video_id"]].append(v)
    for vs in by_video.values():
        for i, a in enumerate(vs):
            for b in vs[i + 1 :]:
                s = float(a["vector"] @ b["vector"])
                (same if a["name"] == b["name"] else diff).append(s)
    if same and diff:
        print(f"\nWithin a video: {len(same)} pairs of voices given to one person "
              f"(median {np.median(same):.2f}, min {min(same):.2f}); {len(diff)} "
              f"pairs given to different people (median {np.median(diff):.2f}, "
              f"max {max(diff):.2f})")  # fmt: skip


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("sitting")
    s.add_argument("video_id")
    s.add_argument("doc_id", type=int)
    sub.add_parser("interviews")
    sub.add_parser("report")
    args = p.parse_args(argv)
    if args.command == "sitting":
        sitting(args.video_id, args.doc_id)
    elif args.command == "interviews":
        interview_voices()
    else:
        report()


if __name__ == "__main__":
    main()
