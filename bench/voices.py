"""Experiment: how well can a voice recognise the same MP in an interview?

Not part of the app and never loaded into the database. A voice profile is built
for every MP who speaks in a Seimas sitting, from that sitting's recording on the
Seimas YouTube channel ("Atviras Seimas"), labelled by the stenogram: the
stenogram says who speaks in which order, Whisper says when each word was said,
and the two are aligned in order. Each MP's speech in a sitting is embedded by
several speaker models. The profiles are then compared with each other across
sittings, and with the voices people assigned in the reviewed interviews.

Everything stays under data/youtube/voices/ (gitignored). Audio is deleted once
its embeddings are computed; the transcript's word times are kept, so a sitting
is never transcribed twice. Downloads take the YouTube harvest lock and run one
at a time. From files/:

    uv run --group youtube python -m bench.voices channel
    uv run --group youtube --group asr --group bench \
        python -m bench.voices run --sittings 12
    uv run --group youtube --group asr --group bench python -m bench.voices interviews
    uv run --group bench python -m bench.voices report [--model NAME]

run does one step at a time: the reviewed interviews, then sittings, each
downloaded, transcribed (Whisper in a child process), aligned and embedded by one
speaker model after another, before the next begins. Sittings are chosen so that
every MP reaches TARGET sittings; nobody is picked by name.
"""

from __future__ import annotations

import argparse
import bisect
import fcntl
import importlib
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import psycopg

from ingest import interviews, youtube, youtube_asr
from ingest.db import DATABASE_URL

ROOT = youtube.ROOT / "voices"
SITTINGS = ROOT / "sittings"
CHANNEL = "https://www.youtube.com/channel/UCN6ZSYI-7pxml6bE_zrTgow"  # Atviras Seimas
SR = interviews.SAMPLE_RATE
PIECE = 10.0  # seconds of audio per embedding
MIN_PIECE = 3.0
EDGE = 1.0  # seconds trimmed from each end of an aligned turn
MIN_TURN = 5.0  # seconds a turn needs before it is used
ANCHOR = 3  # words in an n-gram that anchors the stenogram to the transcript
MIN_DENSITY = 0.15  # anchored words per stenogram word for a turn to count
SITTING_SECONDS = 120.0  # at most this much of an MP's speech per sitting
INTERVIEW_SECONDS = 180.0  # at most this much of each interview voice
MIN_VOICE = 20.0  # seconds a voice needs in an interview before it is tested
TARGET = 3  # sittings each MP should speak in, for profiles and a held-out test
MIN_MINUTES = 1.0  # estimated minutes of speech for a sitting to count for an MP
MAX_SITTING = 5 * 3600  # seconds; longer streams hold long breaks
CHUNK = 1200.0  # seconds of audio Whisper is given at a time
THREADS = 4  # per speaker model: the machine stays usable

RELEASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
# Speaker models released for sherpa-onnx, with the release's checksums.
MODELS = {
    "resnet34": (
        "wespeaker_en_voxceleb_resnet34.onnx",
        "5ef208a9da1453335308a6b6f4e6dfbd7e183a38b604de0a57664f45d257fe94",
    ),
    "resnet293": (
        "wespeaker_en_voxceleb_resnet293_LM.onnx",
        "f65dbc820e534eef64ae12d1e289e20244d60e60f7f00d7b092092b1c458be2e",
    ),
    "campplus": (
        "wespeaker_en_voxceleb_CAM++_LM.onnx",
        "231fe146b6ee64ffc39042e9953a1640fa3bd28c043ff3fcf0ea619e3aacb7ae",
    ),
    "titanet": (
        "nemo_en_titanet_large.onnx",
        "d51abcf31717ef28162f26acb9d44dd4127c3d44c9b8624f699f3425daca8e77",
    ),
    "eres2netv2": (
        "3dspeaker_speech_eres2netv2_sv_zh-cn_16k-common.onnx",
        "eda0bf86422a9725a3523d5a1d3d75dedf340664e0ba65cfc1c7b2a78b6cf0b5",
    ),
    "campplus_zh_en": (
        "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
        "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b",
    ),
}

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
    with path.open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


# --- Finding the sittings ---------------------------------------------------


def channel() -> None:
    """List the channel's videos and streams (titles only) into channel.json."""
    from yt_dlp import YoutubeDL

    found = read(ROOT / "channel.json", {})
    for tab in ("streams", "videos"):
        options = interviews.audio.ydl_options(
            extract_flat=True, skip_download=True, lazy_playlist=True
        )
        with YoutubeDL(options) as ydl:
            info = ydl.extract_info(f"{CHANNEL}/{tab}", download=False, process=False)
            for e in info.get("entries") or []:
                if e and e.get("id"):
                    found[e["id"]] = {"title": e.get("title") or "", "tab": tab,
                                      "duration": e.get("duration")}  # fmt: skip
    ROOT.mkdir(parents=True, exist_ok=True)
    write(ROOT / "channel.json", found)
    print(f"{len(found)} videos listed")


def sitting_videos() -> dict[int, str]:
    """Stenogram document id -> the channel video of that sitting, where the date
    and the part of the day (morning, evening, ...) single out one video."""
    videos = defaultdict(list)
    for vid, v in read(ROOT / "channel.json", {}).items():
        title = v["title"].lower()
        m = DATE.search(title)
        too_long = (v.get("duration") or 0) > MAX_SITTING
        if (
            m
            and "seimo" in title
            and "posėd" in title
            and not OTHER.search(title)
            and not too_long
        ):
            videos["-".join(m.groups())].append((vid, title))
    with psycopg.connect(DATABASE_URL) as conn:
        docs = conn.execute(
            "SELECT id, title FROM documents WHERE doc_type = 'stenogram'"
        ).fetchall()
    found = {}
    for doc_id, title in docs:
        m = DATE.search(title)
        if not m:
            continue
        same_day = videos.get("-".join(m.groups()), [])
        part = next((p for p in PARTS if p in title.lower()), None)
        if part:
            hits = [vid for vid, t in same_day if part in t]
        else:
            hits = [vid for vid, t in same_day if not any(p in t for p in PARTS)]
        if len(hits) == 1:
            found[doc_id] = hits[0]
    return found


def stenogram_minutes() -> dict[int, dict[int, float]]:
    """Stenogram id -> MP id -> estimated minutes spoken (words / 130 a minute)."""
    with psycopg.connect(DATABASE_URL) as conn:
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


def done_sittings() -> dict[str, dict]:
    return {f.parent.name: read(f) for f in SITTINGS.glob("*/meta.json") if f.exists()}


def choose(count: int, skip=()) -> list[tuple[int, str]]:
    """The next sittings, greedily: each adds the most MPs who are still short of
    TARGET sittings. Every MP counts the same; nobody is picked by name."""
    videos = sitting_videos()
    minutes = stenogram_minutes()
    have = Counter()
    for meta in done_sittings().values():
        for mp, m in minutes.get(meta["doc_id"], {}).items():
            have[mp] += m >= MIN_MINUTES
    taken = {meta["doc_id"] for meta in done_sittings().values()}
    left = {d: v for d, v in videos.items()
            if d not in taken and d not in skip and d in minutes}  # fmt: skip
    chosen = []
    for _ in range(count):

        def gain(d):
            return sum(
                1
                for mp, m in minutes[d].items()
                if m >= MIN_MINUTES and have[mp] < TARGET
            )

        if not left:
            break
        best = max(left, key=lambda d: (gain(d), -d))
        if gain(best) == 0:
            break
        chosen.append((best, left.pop(best)))
        for mp, m in minutes[best].items():
            have[mp] += m >= MIN_MINUTES
    return chosen


# --- Audio, transcript and alignment ----------------------------------------


def fetch_wav(video_id: str, folder: Path) -> Path:
    """The video's audio as 16 kHz mono WAV, written whole or not at all."""
    wav = folder / "audio.wav"
    if wav.exists():
        return wav
    folder.mkdir(parents=True, exist_ok=True)
    audio = importlib.import_module("ingest.interviews.audio")
    audio.MAX_AUDIO_BYTES = 900 * 1024**2  # a sitting runs for hours
    with harvest_lock():
        source = audio.download_audio(interviews.watch_url(video_id), folder)
    part = folder / "audio.part.wav"
    interviews.to_wav(source, part)
    part.replace(wav)
    source.unlink()
    return wav


def transcribe(folder: Path) -> list[dict]:
    """Timed words, from the harvest's pinned Whisper model, run in a process of
    its own so that its memory is returned before embedding starts."""
    out = folder / "words.json"
    if not out.exists():
        subprocess.run(
            [sys.executable, "-m", "bench.voices", "transcribe", str(folder)],
            check=True,
        )
    return json.loads(out.read_text())


def whisper_words(folder: Path) -> None:
    os.environ.setdefault("HF_HOME", str(youtube.ROOT / "models"))
    import mlx_whisper
    from huggingface_hub import snapshot_download

    model = snapshot_download(
        youtube_asr.MODEL_REPO,
        revision=youtube_asr.MODEL_REVISION,
        allow_patterns=["config.json", "*.safetensors", "*.npz"],
    )
    # In chunks, so that memory stays bounded however long the sitting runs.
    audio = Wav(folder / "audio.wav")
    total = audio.file.getnframes() / SR
    words = []
    for start in np.arange(0.0, total, CHUNK):
        result = mlx_whisper.transcribe(
            audio[start, min(start + CHUNK, total)],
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
        print(f"{folder.name}: transcribed {min(start + CHUNK, total) / 60:.0f} of "
              f"{total / 60:.0f} min", flush=True)  # fmt: skip
    write(folder / "words.json", words)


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
        spans.append({"name": turn["name"], "mp_id": turn["mp_id"],
                      "start": start, "end": end, "anchors": len(ys)})  # fmt: skip
    return spans


# --- Embedding --------------------------------------------------------------


def extractor(name: str):
    import sherpa_onnx

    voices = importlib.import_module("ingest.interviews.voices")
    filename, sha = MODELS[name]
    path = voices.MODELS / filename
    if not (path.exists() and voices.audio.sha256(path) == sha):
        voices.fetch_model({"url": RELEASE + filename, "path": filename,
                            "sha256": sha})  # fmt: skip
    config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
        model=str(path), num_threads=THREADS
    )
    return sherpa_onnx.SpeakerEmbeddingExtractor(config)


def pieces(spans: list[tuple[float, float]], limit: float) -> list[tuple]:
    """PIECE-second pieces of the spans, at most `limit` seconds of them, spread
    evenly over all the spans."""
    every = []
    for start, end in spans:
        t = start
        while end - t >= MIN_PIECE:
            every.append((t, min(t + PIECE, end)))
            t += PIECE
    keep = int(limit // PIECE)
    if len(every) > keep:
        every = [every[i] for i in np.linspace(0, len(every) - 1, keep).astype(int)]
    return every


class Wav:
    """A 16 kHz mono WAV file read piece by piece: a sitting runs for hours."""

    def __init__(self, path: Path):
        import wave

        self.file = wave.open(str(path))

    def __getitem__(self, span: tuple[float, float]) -> np.ndarray:
        start, end = span
        self.file.setpos(min(int(start * SR), self.file.getnframes()))
        frames = self.file.readframes(max(0, int((end - start) * SR)))
        return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


def embed_groups(audio: Wav, groups: list[list[tuple]]) -> dict[str, np.ndarray]:
    """Model name -> one unit vector per group of pieces (the mean of the pieces'
    unit vectors). One model is loaded at a time."""
    out = {}
    for name in MODELS:
        ex = extractor(name)
        rows = []
        for parts in groups:
            vectors = []
            for span in parts:
                stream = ex.create_stream()
                stream.accept_waveform(SR, audio[span])
                stream.input_finished()
                v = np.array(ex.compute(stream))
                vectors.append(v / np.linalg.norm(v))
            mean = np.mean(vectors, axis=0)
            rows.append(mean / np.linalg.norm(mean))
        out[name] = np.array(rows)
        del ex
    return out


def save(folder: Path, items: list[dict], vectors: dict[str, np.ndarray]) -> None:
    np.savez(folder / "vectors.npz", **vectors)
    write(folder / "items.json", items)


def embed_sitting(folder: Path) -> None:
    spans = read(folder / "spans.json")
    by_mp = defaultdict(list)
    for s in spans:
        if s["mp_id"] is not None:
            by_mp[s["mp_id"]].append(s)
    items, groups = [], []
    for mp_id, turns in sorted(by_mp.items()):
        parts = pieces([(t["start"], t["end"]) for t in turns], SITTING_SECONDS)
        if parts:
            items.append({"mp_id": mp_id, "name": turns[0]["name"], "turns": len(turns),
                          "seconds": round(sum(e - s for s, e in parts))})  # fmt: skip
            groups.append(parts)
    save(folder, items, embed_groups(Wav(folder / "audio.wav"), groups))
    (folder / "audio.wav").unlink()
    print(f"{folder.name}: {len(items)} MPs embedded; audio deleted", flush=True)


def sitting(doc_id: int, vid: str) -> bool:
    """One sitting from download to embeddings; False if the audio did not
    download."""
    folder = SITTINGS / vid
    if (folder / "vectors.npz").exists():
        return True
    folder.mkdir(parents=True, exist_ok=True)
    write(folder / "meta.json", {"video_id": vid, "doc_id": doc_id})
    try:
        fetch_wav(vid, folder)
    except Exception as exc:  # one attempt per sitting, never a retry loop
        print(f"{vid}: audio not downloaded ({exc})", flush=True)
        (folder / "meta.json").unlink()
        return False
    if not (folder / "spans.json").exists():
        spans = align(stenogram_turns(doc_id), transcribe(folder))
        write(folder / "spans.json", spans)
        seconds = sum(s["end"] - s["start"] for s in spans if s["mp_id"])
        print(f"{vid} (doc {doc_id}): {len(spans)} turns aligned, "
              f"{seconds / 60:.0f} min of MPs", flush=True)  # fmt: skip
    embed_sitting(folder)
    return True


def run(count: int) -> None:
    """One step at a time: the reviewed interviews, the sittings already started,
    then `count` new ones. Stops after two failed downloads in a row."""
    interview_voices()
    for old in SITTINGS.glob("*/turns.json"):  # the October run: words are kept
        meta = old.parent / "meta.json"
        if not meta.exists() and (old.parent / "words.json").exists():
            write(meta, {"video_id": old.parent.name, "doc_id": read(old)["doc_id"]})
    started = [(m["doc_id"], v) for v, m in done_sittings().items()
               if not (SITTINGS / v / "vectors.npz").exists()]  # fmt: skip
    failures, new, failed = 0, 0, set()
    while True:
        if started:
            doc_id, vid = started.pop(0)
        else:
            nxt = choose(1, skip=failed) if new < count else []
            if not nxt:
                break
            (doc_id, vid), new = nxt[0], new + 1
        if sitting(doc_id, vid):
            failures = 0
        else:
            failed.add(doc_id)
            failures += 1
            if failures >= 2:
                print("two downloads failed in a row; stopping", flush=True)
                return


def interview_voices() -> None:
    """Embed each reviewed interview voice with at least MIN_VOICE seconds."""
    for job in interviews.all_jobs():
        if job.get("state") != "loaded" or not job.get("assignment"):
            continue
        vid = job["video_id"]
        folder = ROOT / "interviews" / vid
        if (folder / "vectors.npz").exists():
            continue
        utterances = json.loads(
            (interviews.job_dir(vid) / "utterances.json").read_text()
        )
        spans = defaultdict(list)
        for u in utterances:
            if u.get("voice") is not None:
                spans[str(u["voice"])].append((u["start"], u["end"]))
        try:
            wav = fetch_wav(vid, folder)
        except Exception as exc:  # one attempt per video; never retried in a loop
            print(f"{vid}: audio not downloaded ({exc}); skipped", flush=True)
            continue
        items, groups = [], []
        for voice, parts in spans.items():
            total = sum(e - s for s, e in parts)
            chosen = pieces(sorted(parts), INTERVIEW_SECONDS)
            if total < MIN_VOICE or not chosen:
                continue
            who = job["assignment"].get(voice)
            person = job["participants"][who] if who is not None else None
            items.append({"voice": voice, "seconds": round(total),
                          "mp_id": person and person.get("mp_id"),
                          "name": person and person.get("name")})  # fmt: skip
            groups.append(chosen)
        save(folder, items, embed_groups(Wav(wav), groups))
        write(folder / "meta.json", {"video_id": vid, "title": job.get("title")})
        wav.unlink()
        print(f"{vid}: {len(items)} voices embedded; audio deleted", flush=True)


# --- Measuring --------------------------------------------------------------


def load(kind: str, model: str) -> list[dict]:
    out = []
    for f in sorted((ROOT / kind).glob("*/vectors.npz")):
        items = read(f.parent / "items.json")
        vectors = np.load(f)[model]
        for item, v in zip(items, vectors, strict=True):
            out.append({**item, "source": f.parent.name, "vector": v})
    return out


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
    sitting_count = len(list(SITTINGS.glob("*/vectors.npz")))
    interview_count = len(list((ROOT / "interviews").glob("*/vectors.npz")))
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
    sub.add_parser("channel")
    h = sub.add_parser("run")
    h.add_argument("--sittings", type=int, default=12)
    t = sub.add_parser("transcribe")
    t.add_argument("folder", type=Path)
    sub.add_parser("interviews")
    r = sub.add_parser("report")
    r.add_argument("--model")
    args = p.parse_args(argv)
    if args.command == "channel":
        channel()
    elif args.command == "run":
        run(args.sittings)
    elif args.command == "transcribe":
        whisper_words(args.folder)
    elif args.command == "interviews":
        interview_voices()
    else:
        report(args.model)


if __name__ == "__main__":
    main()
