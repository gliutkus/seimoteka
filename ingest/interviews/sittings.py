"""Voice samples from Seimas sittings, labelled by the stenogram.

The Seimas YouTube channel "Atviras Seimas" publishes whole sittings, and each
sitting's stenogram is in the database: it says who speaks and in what order.
Whisper says when each word was said. Word triples found exactly once in both,
kept only where they run in the same order, give each stenogram turn a start and
an end. Each MP's turns in a sitting are then embedded by the chosen speaker
models into one voice sample (ingest.interviews.profiles), and the audio is
deleted.

Sittings are chosen by one rule for everyone: greedily, the sitting that brings
the most MPs who still have fewer than TARGET sittings. With --every, the rule
is instead the sitting that brings the most minutes of speech to MPs who still
have under GOAL_MINUTES in all, counting short turns too, so that MPs who seldom
speak get a voice profile as well. Nobody is picked by name.
One sitting is processed at a time, downloads take the YouTube harvest lock, and
Whisper runs in a process of its own so its memory is returned before embedding.
Working files (word times, aligned turns) stay in data/youtube/voices/sittings/;
the voice samples go to the profile store. From files/:

    uv run --group youtube python -m ingest.interviews.sittings channel
    uv run --group youtube --group asr python -m ingest.interviews.sittings \
        run --sittings 12 [--every]
"""

from __future__ import annotations

import argparse
import bisect
import fcntl
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path

import psycopg

from .. import config, youtube, youtube_asr
from . import audio, jobs, profiles

ROOT = youtube.ROOT / "voices"
WORK = ROOT / "sittings"
CHANNEL = "https://www.youtube.com/channel/UCN6ZSYI-7pxml6bE_zrTgow"
EDGE = 1.0  # seconds trimmed from each end of an aligned turn
MIN_TURN = 5.0  # seconds a turn needs before it is used
ANCHOR = 3  # words in an n-gram that anchors the stenogram to the transcript
MIN_DENSITY = 0.15  # anchored words per stenogram word for a turn to count
SITTING_SECONDS = 120.0  # at most this much of an MP's speech per sitting
TARGET = 3  # sittings each MP should speak in
MIN_MINUTES = 1.0  # estimated minutes of speech for a sitting to count for an MP
GOAL_MINUTES = 2.0  # estimated minutes each MP should have with --every
MAX_SITTING = 5 * 3600  # seconds; longer streams hold long breaks
CHUNK = 1200.0  # seconds of audio Whisper is given at a time
MAX_AUDIO_BYTES = 900 * 1024**2  # a sitting runs for hours

TOKEN = re.compile(r"[^\W_]+")
HEADING = re.compile(r"^[A-ZĄČĘĖĮŠŲŪŽ. -]{2,60}(?:\([^)]*\))?\.\s*")
ASIDE = re.compile(r"\([^)]*\)")
DATE = re.compile(r"(\d{4})[-. ](\d{2})[-. ](\d{2})")
OTHER = re.compile(r"komitet|komisij|frakcij|valdyb|seniūn|grupė|konferenc|forum")
PARTS = ("rytinis", "vakarinis", "neeilinis", "nenumatytas", "papildomas")


def tokens(text: str) -> list[str]:
    return [t.lower() for t in TOKEN.findall(text)]


def read(path: Path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def write(path: Path, data) -> None:
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(data, ensure_ascii=False))
    part.replace(path)


@contextmanager
def harvest_lock():
    """Downloads never overlap a YouTube harvest or an interview job."""
    path = youtube.ROOT / "harvest.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


# --- Finding the sittings ---------------------------------------------------


def channel() -> None:
    """List the channel's videos and streams (titles only) into channel.json."""
    from yt_dlp import YoutubeDL

    found = read(ROOT / "channel.json", {})
    for tab in ("streams", "videos"):
        options = audio.ydl_options(
            extract_flat=True, skip_download=True, lazy_playlist=True
        )
        with YoutubeDL(options) as ydl:
            info = ydl.extract_info(f"{CHANNEL}/{tab}", download=False, process=False)
            for e in info.get("entries") or []:
                vid = e.get("id") if e else None
                if vid and jobs.VIDEO_ID.fullmatch(str(vid)):
                    found[vid] = {
                        "title": e.get("title") or "",
                        "tab": tab,
                        "duration": e.get("duration"),
                    }
    ROOT.mkdir(parents=True, exist_ok=True)
    write(ROOT / "channel.json", found)
    print(f"{len(found)} videos listed")


def is_sitting(title: str, duration: float | None) -> bool:
    """A plenary sitting's title, not a committee's, and not an all-day stream."""
    t = title.lower()
    return (
        bool(DATE.search(t))
        and "seimo" in t
        and "posėd" in t
        and not OTHER.search(t)
        and (duration or 0) <= MAX_SITTING
    )


def match_videos(listing: dict, stenograms: list[tuple[int, str]]) -> dict[int, str]:
    """Stenogram id -> its sitting's video, where the date and the part of the day
    (morning, evening, ...) single out one video."""
    by_day = defaultdict(list)
    for vid, v in listing.items():
        if is_sitting(v["title"], v.get("duration")):
            day = "-".join(DATE.search(v["title"]).groups())
            by_day[day].append((vid, v["title"].lower()))
    found = {}
    for doc_id, title in stenograms:
        m = DATE.search(title)
        if not m:
            continue
        same_day = by_day.get("-".join(m.groups()), [])
        part = next((p for p in PARTS if p in title.lower()), None)
        if part:
            hits = [vid for vid, t in same_day if part in t]
        else:
            hits = [vid for vid, t in same_day if not any(p in t for p in PARTS)]
        if len(hits) == 1:
            found[doc_id] = hits[0]
    return found


def sitting_videos(conn) -> dict[int, str]:
    docs = conn.execute(
        "SELECT id, title FROM documents WHERE doc_type = 'stenogram'"
    ).fetchall()
    return match_videos(read(ROOT / "channel.json", {}), docs)


def stenogram_minutes(conn) -> dict[int, dict[int, float]]:
    """Stenogram id -> MP id -> estimated minutes spoken (words / 130 a minute)."""
    rows = conn.execute(
        "SELECT document_id, speaker_mp_id, "
        "sum(array_length(regexp_split_to_array(content, '\\s+'), 1)) "
        "FROM chunks JOIN documents d ON d.id = document_id "
        "WHERE d.doc_type = 'stenogram' AND speaker_mp_id IS NOT NULL "
        "GROUP BY 1, 2"
    ).fetchall()
    minutes: dict[int, dict[int, float]] = defaultdict(dict)
    for doc_id, mp_id, words in rows:
        minutes[doc_id][mp_id] = words / 130
    return minutes


def started() -> dict[str, dict]:
    """Video id -> meta for every sitting begun, finished or not."""
    return {f.parent.name: read(f) for f in WORK.glob("*/meta.json")}


def greedy(minutes, videos, taken, count) -> list[tuple[int, str]]:
    """The next `count` sittings: each adds the most MPs who are still short of
    TARGET sittings. Every MP counts the same; nobody is picked by name."""
    have = Counter()
    for doc_id in taken:
        for mp, m in minutes.get(doc_id, {}).items():
            have[mp] += m >= MIN_MINUTES
    left = {d: v for d, v in videos.items() if d not in taken and d in minutes}
    chosen = []

    def gain(d):
        return sum(
            1 for mp, m in minutes[d].items() if m >= MIN_MINUTES and have[mp] < TARGET
        )

    while left and len(chosen) < count:
        best = max(left, key=lambda d: (gain(d), -d))
        if gain(best) == 0:
            break
        chosen.append((best, left.pop(best)))
        for mp, m in minutes[best].items():
            have[mp] += m >= MIN_MINUTES
    return chosen


def greedy_every(minutes, videos, taken, count) -> list[tuple[int, str]]:
    """The next `count` sittings for MPs who still have under GOAL_MINUTES of
    estimated speech in the sittings taken: each brings them the most minutes,
    up to the goal. Every MP counts the same; nobody is picked by name."""
    have = Counter()
    for doc_id in taken:
        for mp, m in minutes.get(doc_id, {}).items():
            have[mp] += m
    left = {d: v for d, v in videos.items() if d not in taken and d in minutes}
    chosen = []

    def gain(d):
        return sum(
            min(m, GOAL_MINUTES - have[mp])
            for mp, m in minutes[d].items()
            if have[mp] < GOAL_MINUTES
        )

    while left and len(chosen) < count:
        best = max(left, key=lambda d: (gain(d), -d))
        if gain(best) <= 0:
            break
        chosen.append((best, left.pop(best)))
        for mp, m in minutes[best].items():
            have[mp] += m
    return chosen


# --- Audio, transcript and alignment ----------------------------------------


def fetch_wav(video_id: str, folder: Path) -> Path:
    """The video's audio as 16 kHz mono WAV, written whole or not at all."""
    wav = folder / "audio.wav"
    if wav.exists():
        return wav
    folder.mkdir(parents=True, exist_ok=True)
    before = audio.MAX_AUDIO_BYTES
    audio.MAX_AUDIO_BYTES = max(before, MAX_AUDIO_BYTES)
    try:
        with harvest_lock():
            source = audio.download_audio(jobs.watch_url(video_id), folder)
    finally:
        audio.MAX_AUDIO_BYTES = before
    part = folder / "audio.part.wav"
    try:
        audio.to_wav(source, part)
        part.replace(wav)
    finally:
        source.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
    return wav


def transcribe(folder: Path) -> list[dict]:
    """Timed words, from the harvest's pinned Whisper model, run in a process of
    its own so that its memory is returned before embedding starts."""
    out = folder / "words.json"
    if not out.exists():
        subprocess.run(
            [sys.executable, "-m", "ingest.interviews.sittings", "transcribe",
             str(folder)],
            check=True,
            timeout=3600,
        )  # fmt: skip
    return json.loads(out.read_text())


def whisper_words(folder: Path) -> None:
    import numpy as np

    os.environ.setdefault("HF_HOME", str(youtube.ROOT / "models"))
    import mlx_whisper
    from huggingface_hub import snapshot_download

    model = snapshot_download(
        youtube_asr.MODEL_REPO,
        revision=youtube_asr.MODEL_REVISION,
        allow_patterns=["config.json", "*.safetensors", "*.npz"],
    )
    # In chunks, so that memory stays bounded however long the sitting runs.
    wav = profiles.Wav(folder / "audio.wav")
    total = wav.seconds()
    words = []
    for start in np.arange(0.0, total, CHUNK):
        result = mlx_whisper.transcribe(
            wav[start, min(start + CHUNK, total)],
            path_or_hf_repo=model,
            language="lt",
            verbose=None,
            condition_on_previous_text=False,
            word_timestamps=True,
            hallucination_silence_threshold=2.0,
        )
        words += [
            {"w": t, "start": start + float(w["start"]), "end": start + float(w["end"])}
            for s in result["segments"]
            for w in s.get("words") or []
            for t in tokens(w["word"])[:1]
        ]
        done = min(start + CHUNK, total)
        print(f"{folder.name}: transcribed {done / 60:.0f} of {total / 60:.0f} min",
              flush=True)  # fmt: skip
    write(folder / "words.json", words)


def stenogram_turns(conn, doc_id: int) -> list[dict]:
    """Speaker turns in order; consecutive chunks of one speaker are one turn."""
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
    """Each turn's time span, from n-grams found exactly once in both texts, each
    inside one turn, kept only where they run in the same order (a longest
    increasing subsequence)."""
    steno = [(t, i) for i, turn in enumerate(turns) for t in turn["tokens"]]
    heard = [w["w"] for w in words]

    def grams(seq):
        found = defaultdict(list)
        for k in range(len(seq) - ANCHOR + 1):
            found[tuple(seq[k : k + ANCHOR])].append(k)
        return {g: p[0] for g, p in found.items() if len(p) == 1}

    # An anchor lies inside one turn, so no turn runs into the next speaker's.
    a = {g: x for g, x in grams([t for t, _ in steno]).items()
         if steno[x][1] == steno[x + ANCHOR - 1][1]}  # fmt: skip
    b = grams(heard)
    pairs = sorted((a[g], b[g]) for g in a.keys() & b.keys())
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
        spans.append({"name": turn["name"], "mp_id": turn["mp_id"],
                      "start": start, "end": end, "anchors": len(ys)})  # fmt: skip
    return spans


# --- One sitting ------------------------------------------------------------


def embed_sitting(folder: Path, models=profiles.CHOSEN) -> None:
    """Each MP's aligned turns in the sitting become one voice sample."""
    by_mp = defaultdict(list)
    for s in read(folder / "spans.json"):
        if s["mp_id"] is not None:
            by_mp[s["mp_id"]].append(s)
    items, groups = [], []
    for mp_id, turns in sorted(by_mp.items()):
        parts = profiles.pieces([(t["start"], t["end"]) for t in turns],
                                SITTING_SECONDS)  # fmt: skip
        if parts:
            items.append({"mp_id": mp_id, "name": turns[0]["name"],
                          "turns": len(turns),
                          "seconds": round(sum(e - s for s, e in parts))})  # fmt: skip
            groups.append(parts)
    if not groups:
        (folder / "audio.wav").unlink(missing_ok=True)
        print(f"{folder.name}: 0 MPs aligned; audio deleted", flush=True)
        return
    wav = profiles.Wav(folder / "audio.wav")
    try:
        vectors = profiles.embed_groups(wav, groups, models)
    finally:
        if hasattr(wav, "close"):
            wav.close()
    profiles.save_samples("sittings", folder.name, items, vectors)
    (folder / "audio.wav").unlink(missing_ok=True)
    print(f"{folder.name}: {len(items)} MPs embedded; audio deleted", flush=True)


def sitting(conn, doc_id: int, vid: str) -> bool:
    """One sitting from download to voice samples; False if the audio did not
    download."""
    if profiles.has_samples("sittings", vid):
        return True
    folder = WORK / vid
    folder.mkdir(parents=True, exist_ok=True)
    write(folder / "meta.json", {"video_id": vid, "doc_id": doc_id})
    try:
        fetch_wav(vid, folder)
    except Exception as exc:  # one attempt per sitting, never a retry loop
        print(f"{vid}: audio not downloaded ({exc})", flush=True)
        (folder / "meta.json").unlink()
        return False
    if not (folder / "spans.json").exists():
        spans = align(stenogram_turns(conn, doc_id), transcribe(folder))
        write(folder / "spans.json", spans)
        seconds = sum(s["end"] - s["start"] for s in spans if s["mp_id"])
        print(f"{vid} (doc {doc_id}): {len(spans)} turns aligned, "
              f"{seconds / 60:.0f} min of MPs", flush=True)  # fmt: skip
    embed_sitting(folder)
    return True


def run(count: int, every: bool = False) -> None:
    """Sittings already started, then up to `count` new ones, one at a time,
    chosen by greedy() or, with `every`, by greedy_every(). Stops after two failed
    downloads in a row."""
    choose = greedy_every if every else greedy
    with psycopg.connect(config.DATABASE_URL) as conn:
        videos = sitting_videos(conn)
        minutes = stenogram_minutes(conn)
        begun = started()
        queue = [(m["doc_id"], v) for v, m in begun.items()
                 if not profiles.has_samples("sittings", v)]  # fmt: skip
        taken = {m["doc_id"] for m in begun.values()}
        failures, new = 0, 0
        while True:
            if queue:
                doc_id, vid = queue.pop(0)
            else:
                nxt = choose(minutes, videos, taken, 1) if new < count else []
                if not nxt:
                    break
                (doc_id, vid), new = nxt[0], new + 1
            taken.add(doc_id)
            if sitting(conn, doc_id, vid):
                failures = 0
            else:
                failures += 1
                if failures >= 2:
                    print("two downloads failed in a row; stopping", flush=True)
                    return


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("channel")
    r = sub.add_parser("run")
    r.add_argument("--sittings", type=int, default=12)
    r.add_argument(
        "--every",
        action="store_true",
        help="choose sittings for MPs who still have little speech",
    )
    t = sub.add_parser("transcribe")
    t.add_argument("folder", type=Path)
    args = p.parse_args(argv)
    if args.command == "channel":
        channel()
    elif args.command == "run":
        run(args.sittings, every=args.every)
    else:
        whisper_words(args.folder)


if __name__ == "__main__":
    main()
