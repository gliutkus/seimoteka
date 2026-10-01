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
# and WeSpeaker ResNet34 embeds each voice, both run by sherpa-onnx on the CPU.
THREADS = max(1, min(8, (os.cpu_count() or 2) - 2))
WINDOW_SHIFT = 0.5  # of the 10 s window; pyannote's 0.1 costs 5x the embeddings
CLUSTER_THRESHOLD = 0.5  # sherpa-onnx's default; a larger one merges more voices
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
        "speaker-recongition-models/wespeaker_en_voxceleb_resnet34.onnx",
        "path": "wespeaker_en_voxceleb_resnet34.onnx",
        "sha256": "5ef208a9da1453335308a6b6f4e6dfbd7e183a38b604de0a57664f45d257fe94",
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
    """(start, end, voice) turns, sorted by start. Turns of two voices may overlap."""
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
            num_clusters=voices or -1, threshold=CLUSTER_THRESHOLD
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
    return [(float(r.start), float(r.end), int(r.speaker)) for r in result]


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
