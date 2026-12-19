"""Fetching an interview's page and audio, and transcribing its speech."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .. import transcripts, youtube, youtube_asr
from ..transcripts import FOREIGN_SCRIPT, repetition_loops, whisper_unreliable
from . import jobs

SAMPLE_RATE = 16_000
MAX_SECONDS = 4 * 3600
MAX_AUDIO_BYTES = 250 * 1024**2
LINKED_VIDEO = re.compile(
    r"(?:youtu\.be/|youtube\.com/(?:live/|watch\?v=|shorts/))([\w-]{11})"
)


def ydl_options(**extra) -> dict:
    """The harvester's yt-dlp settings: one retry, bounded timeouts, the delay floor."""
    return {
        "quiet": True,
        "logger": youtube.QuietLogger(),
        "noplaylist": True,
        "socket_timeout": 25,
        "retries": 1,
        "extractor_retries": 1,
        "sleep_interval_requests": max(1, youtube.REQUEST_DELAY),
        "cachedir": str(youtube.ROOT / "extractor_cache"),
        **extra,
    }


def describe(video_id: str, info: dict) -> dict:
    """What the job keeps from the video's page; refuses what cannot be processed."""
    if info.get("live_status") in ("is_live", "is_upcoming"):
        raise ValueError("the video is live or not yet broadcast")
    duration = int(info.get("duration") or 0)
    if duration > MAX_SECONDS:
        raise ValueError(
            f"the video lasts {duration // 60} min; the limit is {MAX_SECONDS // 60}"
        )
    uploaded = info.get("upload_date") or ""
    published = (
        f"{uploaded[:4]}-{uploaded[4:6]}-{uploaded[6:]}" if len(uploaded) == 8 else None
    )
    description = info.get("description") or ""
    linked = sorted(set(LINKED_VIDEO.findall(description)) - {video_id})
    return {
        "title": info.get("title") or video_id,
        "channel": info.get("channel") or info.get("uploader") or "",
        "published": published,
        "duration": duration,
        "description": description[:5000],
        "linked_videos": linked,
    }


def fetch_info(url: str) -> dict:
    from yt_dlp import YoutubeDL

    with YoutubeDL(
        ydl_options(skip_download=True, ignore_no_formats_error=True)
    ) as ydl:
        return ydl.extract_info(url, download=False, process=False)


MIN_FREE_BYTES = 2 * 1024**3


def download_audio(url: str, folder: Path, report=None) -> Path:
    """The video's best audio; `report(done, total)` follows the bytes."""
    from yt_dlp import YoutubeDL

    if shutil.disk_usage(folder).free < MIN_FREE_BYTES:
        raise RuntimeError("less than 2 GiB free disk space for audio download")

    def hook(state: dict) -> None:
        total = state.get("total_bytes") or state.get("total_bytes_estimate")
        if report and total and state.get("status") == "downloading":
            report(min(state.get("downloaded_bytes") or 0, total), total)

    for old in folder.glob("download.*"):
        old.unlink()
    options = ydl_options(
        format="bestaudio/best",
        outtmpl=str(folder / "download.%(ext)s"),
        fragment_retries=1,
        concurrent_fragment_downloads=1,
        max_filesize=MAX_AUDIO_BYTES,
        progress_hooks=[hook],
    )
    with YoutubeDL(options) as ydl:
        ydl.extract_info(url, download=True)
    files = [p for p in folder.glob("download.*") if not p.name.endswith(".part")]
    if not files:
        raise RuntimeError("the audio did not download, or exceeded the size limit")
    return files[0]


def to_wav(source: Path, target: Path) -> None:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(source),
         "-ac", "1", "-ar", str(SAMPLE_RATE), "-sample_fmt", "s16", str(target)],
        check=True,
        timeout=1800,
    )  # fmt: skip


def existing_transcript(video_id: str) -> Path | None:
    """A Whisper transcript of the video with word timings, from the harvest or an
    earlier job."""
    folder = youtube.ROOT / "transcripts" / video_id
    if not folder.exists():
        return None
    versions = sorted(v for v in folder.glob("asr-*") if (v / "asr_raw.json").exists())
    return versions[0] if versions else None


def whisper(job: dict, wav: Path, report=None) -> Path:
    """Transcribe with the harvest's pinned local model, saved as the harvest saves
    a transcript. `report(done, total)` follows the audio transcribed, in frames of
    10 ms."""
    os.environ.setdefault("HF_HOME", str(youtube.ROOT / "models"))
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    import mlx_whisper
    from huggingface_hub import snapshot_download

    model_path = snapshot_download(
        youtube_asr.MODEL_REPO,
        revision=youtube_asr.MODEL_REVISION,
        allow_patterns=["config.json", "*.safetensors", "*.npz"],
    )
    started = time.monotonic()
    restore = follow_whisper(report) if report else None
    try:
        result = mlx_whisper.transcribe(
            str(wav),
            path_or_hf_repo=model_path,
            language="lt",
            task="transcribe",
            verbose=False,
            condition_on_previous_text=False,
            word_timestamps=True,
            hallucination_silence_threshold=2.0,
        )
    finally:
        if restore is not None:
            restore()
    raw = [
        {"text": s["text"], "start": s["start"], "duration": s["end"] - s["start"]}
        for s in result["segments"]
    ]
    video = {
        "video_id": job["video_id"],
        "url": job["url"],
        "title": job.get("title", ""),
    }
    model = f"{youtube_asr.MODEL_REPO}@{youtube_asr.MODEL_REVISION}"
    folder = youtube.export_transcript(video, raw, provider="mlx_whisper", model=model)
    youtube.save(folder / "asr_raw.json", result)
    youtube.save(
        folder / "audio_provenance.json",
        {
            "source_url": job["url"],
            "audio_sha256": sha256(wav),
            "model": youtube_asr.MODEL_REPO,
            "model_revision": youtube_asr.MODEL_REVISION,
            "generated_at": jobs.now(),
            "processing_seconds": round(time.monotonic() - started, 2),
            "review_status": "unreviewed",
            "speaker_attribution": "unverified",
        },
    )
    return folder


def follow_whisper(report):
    """Have mlx_whisper's progress bar report to `report(done, total)`. Returns
    a callable that restores the original tqdm attribute on the transcribe module."""
    from types import SimpleNamespace

    import tqdm

    class Bar(tqdm.tqdm):
        def update(self, n=1):
            shown = super().update(n)
            if self.total:
                report(self.n, self.total)
            return shown

    module = sys.modules["mlx_whisper.transcribe"]
    previous = module.tqdm
    module.tqdm = SimpleNamespace(tqdm=Bar)
    return lambda: setattr(module, "tqdm", previous)


def kept_segments(video_id: str, version: str, segments: list[dict]) -> list[int]:
    """Indexes of the segments chunking may use (see the module docstring)."""
    trimmed = youtube.read(transcripts.TRIMMED / f"{video_id}.json")
    if trimmed and trimmed.get("source_version") == version:
        if trimmed.get("dropped"):
            reason = trimmed["dropped"]
            raise ValueError(
                f"trimming dropped this transcript: {reason['reason']} "
                f"({reason['detail']})"
            )
        return sorted(s["ordinal"] for s in trimmed["segments"])
    loops = repetition_loops(segments)
    return [
        i
        for i, s in enumerate(segments)
        if (s.get("text") or "").strip()
        and not whisper_unreliable(s)
        and not FOREIGN_SCRIPT.search(s.get("text") or "")
        and i not in loops
    ]


def transcript_words(job: dict, wav: Path, report=None) -> tuple[list[dict], dict]:
    """Timed words of the cleaned transcript, and where the transcript came from."""
    version = existing_transcript(job["video_id"])
    reused = version is not None
    if version is None:
        version = whisper(job, wav, report)
    raw = json.loads((version / "asr_raw.json").read_text("utf-8"))
    segments = raw.get("segments") or []
    kept = kept_segments(job["video_id"], version.name, segments)
    words = [
        {"text": w["word"].strip(), "start": float(w["start"]), "end": float(w["end"])}
        for i in kept
        for w in segments[i].get("words") or []
        if w.get("word", "").strip() and w["end"] >= w["start"]
    ]
    if not words:
        raise ValueError("the transcript has no usable speech")
    source = {
        "version": version.name,
        "reused": reused,
        "model": f"{youtube_asr.MODEL_REPO}@{youtube_asr.MODEL_REVISION}",
        "segments": len(segments),
        "segments_kept": len(kept),
    }
    return words, source


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
