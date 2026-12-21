"""Loading reviewed interviews as passages, and removing them."""

from __future__ import annotations

import os
import shutil
import traceback
from datetime import date

import psycopg
from psycopg.types.json import Jsonb

from .. import config, progress, youtube
from ..text import split_long
from . import jobs, profiles, voices

DOC_TYPE = "youtube_interview"
MAX_CHARS = 1500
UNKNOWN_SPEAKER = "Nenustatytas kalbėtojas"
BY_VOICE_NOTE = "atpažinta pagal balsą"  # shown with each passage named by voice
# Passages are cut from turns, and a turn ends wherever the speaker changes. Where
# two voices overlap for a moment, the few words there have no speaker; each such
# crumb split a turn around it into scraps that matched searches by the heading
# alone. Crumbs of up to CRUMB_WORDS words are left out, so a speaker's words on
# either side join into one turn (no word gains a speaker), and passages of fewer
# than MIN_WORDS words ("Taip.") are not written.
CRUMB_WORDS = 4
MIN_WORDS = 5
CHUNK_COLUMNS = (
    "document_id, ordinal, content, speaker_name, speaker_mp_id, fraction, doc_type, "
    "doc_date, source_url, sitting_id, section, section_at, bill_number"
)


def speaker_turns(
    utterances: list[dict], assignment: dict, people: list[dict]
) -> list[dict]:
    """Utterances merged into turns of one assigned person, or of nobody."""
    turns: list[dict] = []
    for u in utterances:
        who = assignment.get(str(u["voice"])) if u["voice"] is not None else None
        if turns and turns[-1]["who"] == who:
            turns[-1]["end"] = u["end"]
            turns[-1]["pieces"].append(u)
        else:
            person = people[who] if who is not None else None
            turns.append(
                {
                    "who": who,
                    "person": person,
                    "start": u["start"],
                    "end": u["end"],
                    "pieces": [u],
                }
            )
    return turns


def turn_chunks(turn: dict, limit: int = MAX_CHARS) -> list[dict]:
    """A turn's text in pieces of at most `limit` characters, split between
    utterances or, inside a long one, at sentence ends; each with its times."""
    chunks: list[dict] = []
    current: dict | None = None
    for piece in turn["pieces"]:
        for text in split_long(piece["text"], limit):
            if current and len(current["text"]) + 1 + len(text) > limit:
                chunks.append(current)
                current = None
            if current is None:
                current = {"start": piece["start"], "end": piece["end"], "text": text}
            else:
                current["text"] += " " + text
                current["end"] = piece["end"]
    if current:
        chunks.append(current)
    return chunks


def heading(job: dict) -> str:
    published = f", paskelbta {job['published']}" if job.get("published") else ""
    channel = job.get("channel") or "YouTube"
    return f"Interviu, {channel}: „{job.get('title') or job['video_id']}“{published}"


def chunk_rows(document_id: int, job: dict, utterances: list[dict]) -> list[tuple]:
    published = date.fromisoformat(job["published"]) if job.get("published") else None
    rows: list[tuple] = []
    kept = [
        u
        for u in utterances
        if u["voice"] is not None or len(u["text"].split()) > CRUMB_WORDS
    ]
    turns = speaker_turns(kept, job.get("assignment") or {}, job["participants"])
    for turn in turns:
        person = turn["person"]
        for piece in turn_chunks(turn):
            if len(piece["text"].split()) < MIN_WORDS:
                continue
            span = f"{jobs.clock(piece['start'])}–{jobs.clock(piece['end'])}"
            speaker = person["name"] if person else UNKNOWN_SPEAKER
            by_voice = person and job.get("named_by") == "voice"
            rows.append(
                (
                    document_id,
                    len(rows),
                    f"{heading(job)}\n[{span}] {speaker}: {piece['text']}",
                    person["name"] if person else None,
                    person["mp_id"] if person else None,
                    None,
                    DOC_TYPE,
                    published,
                    jobs.watch_url(job["video_id"], piece["start"]),
                    None,
                    f"{span} ({BY_VOICE_NOTE})" if by_voice else span,
                    None,
                    None,
                )
            )
    return rows


def document_metadata(job: dict) -> dict:
    people = job["participants"]
    assignment = job.get("assignment") or {}
    by_voice = job.get("named_by") == "voice"
    return {
        "video_id": job["video_id"],
        "channel": job.get("channel"),
        "published": job.get("published"),
        "duration": job.get("duration"),
        "participants": people,
        "voices": [
            {
                "label": v["label"],
                "seconds": v["seconds"],
                "speaker": people[assignment[str(v["voice"])]]["name"]
                if assignment.get(str(v["voice"])) is not None
                else None,
            }
            for v in job.get("voices") or []
        ],
        "unplaced_seconds": job.get("unplaced_seconds"),
        "transcript": job.get("transcript"),
        "speaker_separation": {
            "segmentation": voices.MODEL_FILES["segmentation"]["path"],
            "embedding": voices.MODEL_FILES["embedding"]["path"],
            "window_shift": voices.WINDOW_SHIFT,
            "threshold": voices.CLUSTER_THRESHOLD,
        },
        "named_by": job.get("named_by"),
        "attribution": (
            "voices named by the voice matcher; only passages that match on their "
            "own have a speaker"
            if by_voice
            else "voices assigned by a person; unassigned or overlapping speech has "
            "no speaker"
        ),
        "reviewed_at": job.get("reviewed_at"),
        "linked_videos": job.get("linked_videos") or [],
    }


def delete_document(conn, url: str) -> None:
    """Remove a video's interview and its passages, without relying on a cascade."""
    conn.execute(
        "DELETE FROM chunks WHERE document_id IN "
        "(SELECT id FROM documents WHERE doc_type = %s AND source_url = %s)",
        (DOC_TYPE, url),
    )
    conn.execute(
        "DELETE FROM documents WHERE doc_type = %s AND source_url = %s", (DOC_TYPE, url)
    )


def write_document(conn, job: dict, utterances: list[dict]) -> tuple[int, int]:
    """Replace this video's document and passages in one transaction."""
    published = date.fromisoformat(job["published"]) if job.get("published") else None
    title = f"{job.get('channel') or 'YouTube'}: {job.get('title') or job['video_id']}"
    with conn.transaction():
        delete_document(conn, job["url"])
        document_id = conn.execute(
            "INSERT INTO documents "
            "(doc_type, title, doc_date, term_id, source_url, metadata) "
            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
            (
                DOC_TYPE,
                title,
                published,
                config.TERM_ID,
                job["url"],
                Jsonb(document_metadata(job)),
            ),
        ).fetchone()[0]
        rows = chunk_rows(document_id, job, utterances)
        with (
            conn.cursor() as cur,
            cur.copy(f"COPY chunks ({CHUNK_COLUMNS}) FROM STDIN") as copy,
        ):
            for row in rows:
                copy.write_row(row)
    return document_id, len(rows)


def load(
    video_id: str, *, allow_unlimited: bool = False, conn=None, embedder=None
) -> dict:
    """Load a reviewed job's passages, embed them and refresh the BM25 statistics."""
    from rag import embed, retrieval

    from . import auto

    job = jobs.read_job(video_id)
    if job is None:
        raise SystemExit(f"no job for {video_id}")
    jobs.update(job, pid=os.getpid(), error=None, steps={})
    jobs.enter(job, "loading", "writing passages")
    own = conn is None
    document_id: int | None = None
    try:
        utterances = youtube.read(jobs.job_dir(video_id) / "utterances.json")
        if not utterances:
            raise ValueError("there is no separated transcript; run the job first")
        if not job.get("assignment"):
            raise ValueError("say who each voice is first")
        by_voice = job.get("named_by") == auto.BY_VOICE
        if by_voice:
            utterances = auto.kept_passages(job, utterances)
        key = config.OPENROUTER_API_KEY
        options = {}
        if embedder is not None:
            options["embedder"] = embedder
        elif not embed.local_available(config.EMBEDDING_MODEL):
            if not key:
                raise RuntimeError("OPENROUTER_API_KEY is not set")
            if not allow_unlimited and embed.key_limit(key) is None:
                raise RuntimeError(
                    "the OpenRouter key has no credit limit; confirm to embed anyway"
                )
        conn = conn or psycopg.connect(config.DATABASE_URL, autocommit=True)
        document_id, count = write_document(conn, job, utterances)
        jobs.update(job, stage="embedding passages")
        report = jobs.reporter(job, "passages")
        result = embed.embed_corpus(
            conn,
            model=config.EMBEDDING_MODEL,
            dims=config.EMBEDDING_DIM,
            key=key,
            document_id=document_id,
            progress=lambda done: report(done, count),
            **options,
        )
        jobs.update(job, stage="refreshing search statistics", progress=None)
        retrieval.refresh_stats(conn)
        (jobs.job_dir(video_id) / "audio.wav").unlink(missing_ok=True)
        if not by_voice:  # nobody confirmed these voices
            keep_voice_samples(job)
        return jobs.update(
            job,
            state="loaded",
            stage="",
            pid=None,
            **progress.finish(job, jobs.now()),
            document_id=document_id,
            chunks=count,
            embedding_tokens=result["tokens"],
            loaded_at=jobs.now(),
            recheck=None,
        )
    except Exception as exc:
        traceback.print_exc()
        if document_id is not None and conn is not None:
            try:
                conn.execute("DELETE FROM documents WHERE id = %s", (document_id,))
                retrieval.refresh_stats(conn)
            except Exception:
                traceback.print_exc()
        return jobs.update(
            job,
            state="review",
            stage="",
            pid=None,
            **progress.finish(job, jobs.now()),
            error=f"{type(exc).__name__}: {exc}",
        )
    finally:
        if own and conn is not None:
            conn.close()


def keep_voice_samples(job: dict) -> None:
    """The confirmed voices become voice samples in the local store; a failure
    there never stops the interview from loading."""
    people = {
        voice: job["participants"][index] if index is not None else None
        for voice, index in (job.get("assignment") or {}).items()
    }
    try:
        profiles.confirm(job["video_id"], people)
    except Exception:
        traceback.print_exc()


def remove(video_id: str, conn=None) -> dict | None:
    """Take a video's passages out of the knowledge base; its review stays."""
    from rag import retrieval

    own = conn is None
    conn = conn or psycopg.connect(config.DATABASE_URL, autocommit=True)
    try:
        with conn.transaction():
            delete_document(conn, jobs.watch_url(video_id))
        retrieval.refresh_stats(conn)
    finally:
        if own:
            conn.close()
    try:
        profiles.unconfirm(video_id)
    except Exception:
        traceback.print_exc()
    job = jobs.read_job(video_id)
    if job is None:
        return None
    reviewable = (jobs.job_dir(video_id) / "utterances.json").exists()
    # Taken out, it is reviewed from scratch: the old assignment is not offered.
    return jobs.update(
        job,
        state="review" if reviewable else "failed",
        document_id=None,
        chunks=None,
        assignment={},
        auto_rejected=job.get("auto_rejected") or job.get("named_by") == "voice",
        named_by=None,
        reviewed_at=None,
        round=job.get("round", 0) + 1,
    )


def forget(video_id: str) -> None:
    """Delete a job that is neither running nor loaded, with its files."""
    job = jobs.read_job(video_id)
    if job and jobs.refresh(job)["state"] in (*jobs.RUNNING, "loaded"):
        raise ValueError("a running or loaded job cannot be deleted")
    shutil.rmtree(jobs.job_dir(video_id), ignore_errors=True)
