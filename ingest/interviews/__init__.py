"""Add a YouTube interview to the knowledge base.

Paste a link and name who speaks in it; the rest runs in the background. The
video's page and audio are fetched, the speech is transcribed and the audio is
split by voice. A person then says which voice is whom, and only then are the
speaker turns loaded as passages, embedded and made searchable. The Streamlit
page "Papildyti žinių bazę" (kb_app.py, run locally) drives the steps;
each also runs from the command line, from files/:

    uv run python -m ingest.interviews start LINK --mp "Name Surname" --other "Host"
    uv run python -m ingest.interviews run VIDEO_ID
    uv run python -m ingest.interviews assign VIDEO_ID A=1 B=2 C=-
    uv run python -m ingest.interviews load VIDEO_ID [--allow-unlimited]
    uv run python -m ingest.interviews remove VIDEO_ID
    uv run --group asr python -m ingest.interviews match VIDEO_ID
    uv run --group asr python -m ingest.interviews auto
    uv run python -m ingest.interviews list
    uv run --group asr python -m ingest.interviews prepare 20

A job is data/youtube/interviews/<video id>/job.json. Its state moves through
queued, downloading, transcribing, separating and review, then loading and
loaded; a step that fails records its error. One job is processed at a time,
and downloads take the YouTube harvest lock, so they never overlap a harvest.

What keeps interviews inside the project's rules:
- A voice becomes a named speaker when a person assigns it, or when it clearly
  matches one MP's voice profile (auto.py, ADR 0001); such passages say
  so. Any other voice, and speech where two voices overlap, has no speaker.
  Identity is never inferred from a title or a description.
- A recording shows what was said, not whether it is true; the agent's prompt
  says so for every passage of type youtube_interview.
- The transcript is cleaned before chunking. A video ingest.transcripts already
  trimmed keeps its trimmed segments; any other loses what the same rules remove
  within one video: segments Whisper scored unreliable, mixed-script
  hallucinations and repetition loops.
- The audio is kept only until the interview is loaded, so the review page can
  play each voice; then it is deleted.

The steps live in submodules, each named for what it does: jobs (job.json state
and the worker process), audio (page, audio, transcription), voices (splitting
by voice), worker (one job from link to review), archive (the harvested videos
and their review state), store (loading reviewed interviews), sittings (voice
samples from Seimas sittings), profiles (the local voice profile store), shadow
(the voice matcher's answer, recorded before review and shown after) and auto
(naming without review). Names are
reached through this package as well, looked up when they are used: a test
patches a name in the one module it lives in, and every caller sees the patch.
A submodule uses another's names as module.name for the same reason.
"""

from __future__ import annotations

import importlib

# The names the knowledge-base page uses, by the submodule they live in.
EXPORTS = {
    "archive": (
        "HARVESTED_VERSION",
        "PARTICIPANTS",
        "harvested",
        "hosts_of",
        "mark_no_mp",
        "prepare",
        "review_states",
        "skip",
        "unmark_no_mp",
        "unskip",
        "waiting",
    ),
    "audio": (
        "MAX_AUDIO_BYTES",
        "SAMPLE_RATE",
        "download_audio",
        "fetch_info",
        "kept_segments",
        "to_wav",
        "transcript_words",
    ),
    "jobs": (
        "JOBS",
        "RUNNING",
        "all_jobs",
        "clock",
        "job_dir",
        "launch",
        "participants",
        "read_job",
        "roster",
        "start",
        "update",
        "video_id_of",
        "watch_url",
    ),
    "store": (
        "DOC_TYPE",
        "chunk_rows",
        "delete_document",
        "forget",
        "load",
        "remove",
        "speaker_turns",
        "turn_chunks",
    ),
    "voices": (
        "THREADS",
        "clip_bytes",
        "ensure_models",
        "read_wav",
        "separate_voices",
        "utterances_from",
        "voice_summary",
    ),
    "worker": (
        "add_participant",
        "assign",
        "run",
        "separate_again",
    ),
}
HOME = {name: module for module, names in EXPORTS.items() for name in names}


def __getattr__(name: str):
    """A name from EXPORTS, from its submodule as it is now."""
    if name in HOME:
        return getattr(importlib.import_module(f".{HOME[name]}", __name__), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted([*globals(), *HOME])
