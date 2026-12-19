"""Splitting an interview's audio by voice (sherpa-onnx), and voice clips."""

from __future__ import annotations

import io
import os
import tarfile
import wave
from collections import defaultdict
from pathlib import Path

import requests

from .. import config, youtube
from . import audio

MODELS = youtube.ROOT / "models" / "sherpa-onnx"

# Speaker separation: pyannote segmentation-3.0 finds who is active in each window
# and 3D-Speaker CAM++ embeds each voice, both run by sherpa-onnx on the CPU. Until
# 2026-12-19 WeSpeaker ResNet34 did, and merged two people into one voice
# (VOICES.md). CAM++ splits too finely instead, so join_alike() puts the pieces of
# one person back together.
THREADS = max(1, min(8, (os.cpu_count() or 2) - 2))
WINDOW_SHIFT = 0.5  # of the 10 s window; pyannote's 0.1 costs 5x the embeddings
CLUSTER_THRESHOLD = 0.5  # sherpa-onnx's default; a larger one merges more voices
SAME_PERSON = 0.70  # cosine, averaged over the matcher's two models
MIN_JOINED = 5.0  # seconds a voice needs to be compared with the others
OVERLAP_SHARE = 0.5  # a word two voices each cover this much of is overlapping speech
NEAREST_GAP = 0.5  # seconds: a word in no voice's turn joins a turn this close
UTTERANCE_GAP = 3.0  # seconds of silence that end an utterance of one voice
MODEL_FILES = {
    "segmentation": {
        "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
        "speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2",
        "archive": "sherpa-onnx-pyannote-segmentation-3-0.tar.bz2",
        "archive_sha256": "24615ee884c897d9d2ba09bb4d30da6b"
        "b1b15e685065962db5b02e76e4996488",
        "path": "sherpa-onnx-pyannote-segmentation-3-0/model.onnx",
        "sha256": "220ad67ca923bef2fa91f2390c786097bf305bceb5e261d4af67b38e938e1079",
    },
    "embedding": {
        "url": "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
        "speaker-recongition-models/"
        "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
        "path": "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
        "sha256": "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b",
    },
}


def ensure_models() -> dict[str, Path]:
    """The two speaker models, downloaded once from sherpa-onnx's releases and
    checked against their SHA-256."""
    paths = {}
    for name, spec in MODEL_FILES.items():
        path = MODELS / spec["path"]
        if not (path.exists() and audio.sha256(path) == spec["sha256"]):
            fetch_model(spec)
        paths[name] = path
    return paths


def fetch_model(spec: dict) -> None:
    MODELS.mkdir(parents=True, exist_ok=True)
    target = MODELS / (spec.get("archive") or spec["path"])
    part = target.with_name(target.name + ".part")
    headers = {"User-Agent": config.USER_AGENT}
    with requests.get(spec["url"], stream=True, timeout=60, headers=headers) as r:
        r.raise_for_status()
        with part.open("wb") as out:
            for block in r.iter_content(1 << 20):
                out.write(block)
    if audio.sha256(part) != spec.get("archive_sha256", spec["sha256"]):
        part.unlink()
        raise RuntimeError(f"{target.name}: checksum does not match")
    part.replace(target)
    if "archive" in spec:
        with tarfile.open(target) as tar:
            tar.extract(tar.getmember(spec["path"]), MODELS, filter="data")
        if audio.sha256(MODELS / spec["path"]) != spec["sha256"]:
            raise RuntimeError(f"{spec['path']}: checksum does not match")


def read_wav(path: Path):
    import numpy as np

    with wave.open(str(path)) as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (
            audio.SAMPLE_RATE,
            1,
            2,
        ):
            raise ValueError(f"{path.name} is not 16 kHz mono 16-bit audio")
        frames = w.readframes(w.getnframes())
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


def separate_voices(
    wav: Path, *, voices: int | None = None, progress=None
) -> list[tuple[float, float, int]]:
    """(start, end, voice) turns, sorted by start. Turns of two voices may overlap.
    `voices` is how many people a person heard, if they said."""
    import sherpa_onnx

    models = ensure_models()
    settings = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=str(models["segmentation"]), window_shift_ratio=WINDOW_SHIFT
            ),
            num_threads=THREADS,
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(models["embedding"]), num_threads=THREADS
        ),
        clustering=sherpa_onnx.FastClusteringConfig(
            num_clusters=-1, threshold=CLUSTER_THRESHOLD
        ),
        min_duration_on=0.3,
        min_duration_off=0.5,
    )
    if not settings.validate():
        raise RuntimeError("the speaker separation settings are invalid")
    diarizer = sherpa_onnx.OfflineSpeakerDiarization(settings)

    def report(done, total):
        if progress:
            progress(int(done), int(total))
        return 0

    result = diarizer.process(read_wav(wav), callback=report).sort_by_start_time()
    turns = [(float(r.start), float(r.end), int(r.speaker)) for r in result]
    return join_alike(turns, voice_vectors(wav, turns), voices)


def voice_vectors(wav: Path, turns: list[tuple[float, float, int]]) -> dict:
    """Voice -> (seconds, one vector per matcher model), for the voices with
    enough speech to compare."""
    from . import profiles

    spans = defaultdict(list)
    for start, end, voice in turns:
        spans[voice].append((start, end))
    seconds = {v: sum(e - s for s, e in parts) for v, parts in spans.items()}
    parts = {
        v: profiles.pieces(spans[v], profiles.VOICE_SECONDS)
        for v in sorted(spans)
        if seconds[v] >= MIN_JOINED
    }
    order = [v for v in parts if parts[v]]
    if len(order) < 2:
        return {}
    vectors = profiles.embed_groups(profiles.Wav(wav), [parts[v] for v in order])
    return {
        v: (seconds[v], [rows[i] for rows in vectors.values()])
        for i, v in enumerate(order)
    }


def join_alike(
    turns: list[tuple[float, float, int]], vectors: dict, voices: int | None = None
) -> list[tuple[float, float, int]]:
    """The turns with one person's voices made one. The two most alike voices are
    joined, again and again, while they score SAME_PERSON or more; with the number
    of people given, until that many voices long enough to name are left."""
    import numpy as np

    from . import profiles

    groups = {v: [seconds, list(rows)] for v, (seconds, rows) in vectors.items()}
    into = {v: v for v in vectors}

    def alike(a, b):
        pairs = zip(groups[a][1], groups[b][1], strict=True)
        return float(np.mean([profiles.unit(x) @ profiles.unit(y) for x, y in pairs]))

    while len(groups) > 1:
        long = [v for v in groups if groups[v][0] >= profiles.MIN_VOICE]
        too_many = voices is not None and len(long) > voices
        among = long if too_many else list(groups)
        scored = [
            (alike(a, b), a, b)
            for i, a in enumerate(among)
            for b in among[i + 1 :]
            # The number of people given is kept: only scraps may still join.
            if too_many or voices is None or not (a in long and b in long)
        ]
        score, a, b = max(scored, default=(0.0, 0, 0))
        if not too_many and score < SAME_PERSON:
            break
        (sa, ra), (sb, rb) = groups[a], groups.pop(b)
        groups[a] = [sa + sb, [x * sa + y * sb for x, y in zip(ra, rb, strict=True)]]
        into = {v: a if g == b else g for v, g in into.items()}
    return [(start, end, into.get(v, v)) for start, end, v in turns]


def utterances_from(
    words: list[dict], turns: list[tuple[float, float, int]]
) -> list[dict]:
    """Consecutive words of one voice, with their times.

    A word takes the voice whose turns cover most of it. When a second voice also
    covers at least OVERLAP_SHARE of it, or no turn is within NEAREST_GAP, its
    voice is None: overlapping or unplaced speech is attributed to nobody.
    """
    ordered = sorted(turns)
    utterances: list[dict] = []
    active: list[tuple[float, float, int]] = []
    upcoming = 0
    for word in sorted(words, key=lambda w: (w["start"], w["end"])):
        start, end = word["start"], word["end"]
        while upcoming < len(ordered) and ordered[upcoming][0] < end + NEAREST_GAP:
            active.append(ordered[upcoming])
            upcoming += 1
        active = [t for t in active if t[1] > start - NEAREST_GAP]
        cover: dict[int, float] = defaultdict(float)
        for t_start, t_end, voice in active:
            cover[voice] += max(0.0, min(t_end, end) - max(t_start, start))
        ranked = sorted(cover.items(), key=lambda kv: -kv[1])
        duration = max(end - start, 0.01)
        if ranked and ranked[0][1] > 0:
            overlapping = len(ranked) > 1 and ranked[1][1] >= OVERLAP_SHARE * duration
            voice = None if overlapping else ranked[0][0]
        else:
            near = [
                t
                for t in active
                if t[0] - NEAREST_GAP <= end and start <= t[1] + NEAREST_GAP
            ]
            voices = {t[2] for t in near}
            voice = voices.pop() if len(voices) == 1 else None
        last = utterances[-1] if utterances else None
        if last and last["voice"] == voice and start - last["end"] <= UTTERANCE_GAP:
            last["end"] = end
            last["text"] += " " + word["text"]
        else:
            utterances.append(
                {"voice": voice, "start": start, "end": end, "text": word["text"]}
            )
    for u in utterances:
        u["start"], u["end"] = round(u["start"], 2), round(u["end"], 2)
    return utterances


def voice_summary(utterances: list[dict], samples: int = 4) -> list[dict]:
    """Each voice's talk time, first appearance and sample lines, lettered from the
    voice that talks most."""
    by_voice: dict[int, list[dict]] = defaultdict(list)
    for u in utterances:
        if u["voice"] is not None:
            by_voice[u["voice"]].append(u)
    total = sum(u["end"] - u["start"] for us in by_voice.values() for u in us) or 1.0
    summary = []
    for voice, spoken in by_voice.items():
        seconds = sum(u["end"] - u["start"] for u in spoken)
        candidates = [u for u in spoken if len(u["text"]) >= 40] or spoken
        step = max(1, -(-len(candidates) // samples))
        picks = [
            max(candidates[i : i + step], key=lambda u: u["end"] - u["start"])
            for i in range(0, len(candidates), step)
        ]
        summary.append(
            {
                "voice": voice,
                "seconds": round(seconds),
                "share": round(seconds / total, 3),
                "first": spoken[0]["start"],
                "utterances": len(spoken),
                "samples": [
                    {"start": u["start"], "end": u["end"], "text": u["text"][:300]}
                    for u in picks
                ],
            }
        )
    summary.sort(key=lambda v: (-v["seconds"], v["voice"]))
    for n, entry in enumerate(summary):
        entry["label"] = chr(ord("A") + n) if n < 26 else f"V{n + 1}"
    return summary


def clip_bytes(wav: Path, start: float, end: float) -> bytes:
    """The audio between `start` and `end` as a WAV file, for the review page."""
    with wave.open(str(wav)) as source:
        rate = source.getframerate()
        source.setpos(min(int(start * rate), source.getnframes()))
        frames = source.readframes(max(0, int((end - start) * rate)))
        params = source.getparams()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setparams(params)
        out.writeframes(frames)
    return buffer.getvalue()
