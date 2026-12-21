"""The background worker: one job from its link to the review of its voices."""

from __future__ import annotations

import os
import traceback

from .. import progress, youtube
from . import audio, auto, jobs, shadow, voices


def run(video_id: str) -> dict:
    """Fetch, transcribe and separate one job's video, leaving it ready for review."""
    job = jobs.read_job(video_id)
    if job is None:
        raise SystemExit(f"no job for {video_id}")
    folder = jobs.job_dir(video_id)
    # Before the wait, which can be hours: without a pid the job looks abandoned.
    jobs.update(job, pid=os.getpid(), error=None)
    try:
        with jobs.held(
            jobs.JOBS / "worker.lock", job, "waiting for another interview to finish"
        ):
            # The job may have been changed, removed or taken over during the wait.
            current = jobs.read_job(video_id)
            if current is None or current.get("pid") != os.getpid():
                return current or job
            job = current
            harvest_lock = youtube.ROOT / "harvest.lock"
            with jobs.held(
                harvest_lock, job, "waiting for another YouTube download to finish"
            ):
                jobs.enter(job, "downloading", "reading the video's page")
                jobs.update(
                    job, **audio.describe(video_id, audio.fetch_info(job["url"]))
                )
                if not (folder / "audio.wav").exists():
                    jobs.update(job, stage="downloading the audio")
                    downloaded = audio.download_audio(
                        job["url"], folder, jobs.reporter(job, "bytes")
                    )
                    part_wav = folder / "audio.part.wav"
                    try:
                        jobs.update(job, stage="converting the audio", progress=None)
                        audio.to_wav(downloaded, part_wav)
                        part_wav.replace(folder / "audio.wav")
                    finally:
                        downloaded.unlink(missing_ok=True)
                        part_wav.unlink(missing_ok=True)
            jobs.enter(job, "transcribing")
            words, source = audio.transcript_words(
                job, folder / "audio.wav", jobs.reporter(job, "frames")
            )
            jobs.enter(job, "separating", transcript=source)
            turns = voices.separate_voices(
                folder / "audio.wav",
                voices=job.get("voices_expected"),
                progress=jobs.reporter(job, "steps"),
            )
            utterances = voices.utterances_from(words, turns)
            youtube.save(folder / "utterances.json", utterances)
            jobs.update(job, stage="matching voices", progress=None)
            try:
                shadow.match(job, utterances, folder / "audio.wav")
            except Exception as exc:  # the review does not wait for the matcher
                traceback.print_exc()
                jobs.update(job, shadow={"error": f"{type(exc).__name__}: {exc}"})
            unplaced = sum(
                u["end"] - u["start"] for u in utterances if u["voice"] is None
            )
            jobs.update(
                job,
                state="review",
                stage="",
                pid=None,
                **progress.finish(job, jobs.now()),
                voices=voices.voice_summary(utterances),
                unplaced_seconds=round(unplaced),
                assignment={},
                draft_names=None,
            )
    except Exception as exc:
        traceback.print_exc()
        jobs.update(
            job,
            state="failed",
            stage="",
            pid=None,
            **progress.finish(job, jobs.now()),
            error=f"{type(exc).__name__}: {exc}",
        )
    if job["state"] == "review" and shadow.current(job):
        try:
            return auto.name_and_load(video_id)
        except Exception:  # then a person reviews it
            traceback.print_exc()
            return jobs.read_job(video_id) or job
    return job


def separate_again(video_id: str, voices: int, *, launch_worker: bool = True) -> dict:
    """Run a job under review again with a given number of voices. Its transcript
    is reused, and its audio too while it is kept (it is deleted once loaded, and
    then downloaded again); the assignment of voices starts over."""
    job = jobs.read_job(video_id)
    if job is None or jobs.refresh(job)["state"] != "review":
        raise ValueError("only a job under review can be separated again")
    if not 1 <= voices <= 10:
        raise ValueError("the number of voices must be between 1 and 10")
    job = jobs.update(
        job,
        state="queued",
        stage="",
        voices_expected=voices,
        voices=None,
        assignment={},
        draft_names=None,
        round=job.get("round", 0) + 1,
        reviewed_at=None,
        error=None,
        pid=None,
        steps={},
        progress=None,
    )
    if launch_worker:
        jobs.launch(video_id, "run")
    return job


def add_participant(job: dict, members: dict[str, int], name: str) -> dict:
    """Name one more person who speaks, such as a host, while the voices are
    reviewed: an MP by their roster name, anyone else as typed."""
    if job["state"] != "review":
        raise ValueError("people can be added only while the voices are reviewed")
    is_mp = name in members
    people = jobs.participants(
        members,
        [p["name"] for p in job["participants"] if p["mp_id"]]
        + ([name] if is_mp else []),
        [p["name"] for p in job["participants"] if not p["mp_id"]]
        + ([] if is_mp else [name]),
    )
    # participants() puts MPs first; keep the old order, so assigned indexes hold.
    known = {p["name"] for p in job["participants"]}
    added = [p for p in people if p["name"] not in known]
    return jobs.update(job, participants=[*job["participants"], *added])


def assign(job: dict, assignment: dict[str, int | None]) -> dict:
    """Record who each voice is: a participant's index, or None for nobody."""
    voices = {str(v["voice"]) for v in job.get("voices") or []}
    clean: dict[str, int | None] = {}
    for voice, who in assignment.items():
        if str(voice) not in voices:
            raise ValueError(f"there is no voice {voice}")
        if who is not None and not 0 <= who < len(job["participants"]):
            raise ValueError(f"there is no participant {who}")
        clean[str(voice)] = who
    return jobs.update(job, assignment=clean, reviewed_at=jobs.now(), named_by=None)
