"""YouTube interviews: the reviewed ones for everyone, and the operator's review.

The public catalog lists reviewed episodes and identified speakers only.

Reviewers can save names for prepared videos. Only the operator (ADMIN_EMAILS)
can manage the harvested videos and publish interviews:
start a video, listen to each voice, say whose it is, load it. The work itself is
ingest.interviews', run in its own process; these routes start it and read its
job.json. The recordings and the voice profiles stay on the computer that made
them (docs/adr/0001-automatic-voice-naming.md), so on a server without that
archive the review answers that it is not available and nothing can be started.

Administrator suggestions are assisted reviews and excluded from blind tests.
"""

import logging
import threading
import time
from collections import Counter
from datetime import date
from typing import Annotated

import psycopg
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Cookie,
    Depends,
    HTTPException,
    Path,
    Query,
    Response,
)
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from ingest import config, interviews, youtube, youtube_new
from ingest.interviews import auto, bulk, hosts, jobs, profiles, shadow, sittings
from rag import embed

from . import accounts, activity, publish, restart

log = logging.getLogger(__name__)

CLIP_SECONDS = 12
ARCHIVE_SECONDS = 3600  # how long the list of harvested videos is kept
KEY_SECONDS = 600
PROCESSING = ("downloading", "transcribing", "separating")

VideoId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{11}$")]

# ------------------------------------------------------------------ for everyone


class Speaker(BaseModel):
    name: str
    mp_id: int | None
    seconds: int
    by_voice: bool = Field(
        False, description="Named by the voice matcher; no person listened."
    )


class Interview(BaseModel):
    video_id: str
    title: str
    channel: str
    published: date | None
    duration: int | None
    speakers: list[Speaker] = Field(
        description="The people whose voices were named, most speech first."
    )


INTERVIEWS = """
    SELECT title, doc_date, metadata FROM documents
    WHERE doc_type = 'youtube_interview'
    ORDER BY doc_date DESC NULLS LAST, id DESC"""


def interview(row: dict) -> dict:
    meta = row["metadata"] or {}
    spoken: dict[str, int] = {}
    for voice in meta.get("voices") or []:
        if voice.get("speaker") and voice.get("seconds"):
            name = voice["speaker"]
            spoken[name] = spoken.get(name, 0) + voice["seconds"]
    mp_ids = {
        p["name"]: p.get("mp_id") for p in meta.get("participants") or [] if "name" in p
    }
    channel = meta.get("channel") or "YouTube"
    return {
        "video_id": meta.get("video_id") or "",
        "title": (row["title"] or "").removeprefix(f"{channel}: "),
        "channel": channel,
        "published": row["doc_date"],
        "duration": round(meta["duration"]) if meta.get("duration") else None,
        "speakers": [
            {
                "name": name,
                "mp_id": mp_ids.get(name),
                "seconds": seconds,
                "by_voice": meta.get("named_by") == "voice",
            }
            for name, seconds in sorted(spoken.items(), key=lambda s: (-s[1], s[0]))
        ],
    }


# ------------------------------------------------------------------ the operator's


class Person(BaseModel):
    name: str
    mp_id: int | None


class ArchiveVideo(BaseModel):
    """A harvested video. Who appears is a guess from its title and description."""

    video_id: str
    url: str
    title: str
    channel: str
    published: str | None
    duration: float | None
    evidence: str
    candidates: list[str]
    mentioned: list[str]
    transcribed: bool


class Progress(BaseModel):
    done: float
    total: float
    unit: str


class JobSummary(BaseModel):
    video_id: str
    title: str
    channel: str | None
    published: str | None
    state: str
    people: list[str]
    voices: int
    error: str | None
    recheck: bool
    names_saved: bool
    stage: str
    progress: Progress | None


class Search(BaseModel):
    """The last search for new videos."""

    state: str
    step: str | None
    progress: Progress | None
    finished_at: str | None
    found: int
    added: int
    error: str | None
    additional_voters: list[str]
    cached_roster_as_of: str | None
    minutes_to_wait: int


class MPVoiceCoverage(BaseModel):
    mandate_ended: bool = False
    mp_id: int
    name: str
    sitting_seconds: int
    sittings: int
    interview_seconds: int
    interviews: int
    ready: bool


class VoiceCoverage(BaseModel):
    members: list[MPVoiceCoverage]
    target_sittings: int
    run: int
    bar: int
    right: int
    wrong: int
    miss: int
    quiet: int


def voice_coverage(roster: dict[str, int], found: list[dict]) -> VoiceCoverage:
    """All-time counts only. Never return samples or unreviewed predictions."""
    by_model = [profiles.coverage(model) for model in profiles.CHOSEN]
    seconds, episodes = Counter(), Counter()
    for job in found:
        if job["state"] != "loaded":
            continue
        heard = set()
        for voice in job.get("voices", []):
            index = (job.get("assignment") or {}).get(str(voice["voice"]))
            mp = shadow.reviewer_mp(job, index)
            if mp is not None:
                seconds[mp] += voice["seconds"]
                heard.add(mp)
        episodes.update(heard)
    members = []
    for name, mp in roster.items():
        # Both models embed the same sitting audio. Count the recording once.
        samples = [table[mp] for table in by_model if mp in table]
        sample = max(samples, key=lambda x: x["seconds"], default={})
        members.append(
            MPVoiceCoverage(
                mp_id=mp,
                name=name,
                sitting_seconds=sample.get("seconds", 0),
                sittings=sample.get("sittings", 0),
                interview_seconds=round(seconds[mp]),
                interviews=episodes[mp],
                ready=len(samples) == len(by_model),
            )
        )
    tally = shadow.tally(found)
    return VoiceCoverage(
        members=members,
        target_sittings=sittings.TARGET,
        **{
            key: tally[key] for key in ("run", "bar", "right", "wrong", "miss", "quiet")
        },
    )


class Tally(BaseModel):
    """The voice matcher's blind tests in a row with no wrong name (ADR 0001)."""

    run: int
    bar: int


class Overview(BaseModel):
    available: bool = Field(
        description="Whether this computer holds the recordings' archive."
    )
    states: dict[str, str] = Field(description="Where each harvested video stands.")
    jobs: list[JobSummary]
    search: Search | None
    tally: Tally | None
    mps: list[str]


class Sample(BaseModel):
    start: float
    end: float
    text: str


class Match(BaseModel):
    """The matcher's answer for a voice, sent only after the reviewer's own."""

    named: str | None
    host: str | None
    closest: list[tuple[str, float]]


class Voice(BaseModel):
    voice: str
    label: str
    seconds: int
    share: float
    short: bool = Field(
        description="Too little speech to compare with a voice profile."
    )
    first: float
    samples: list[Sample]
    person: int | None = Field(description="The index of the person it was given to.")
    match: Match | None


class Step(BaseModel):
    name: str
    started: str | None
    finished: str | None


class Recheck(BaseModel):
    label: str
    note: str


class Job(BaseModel):
    has_answers: bool
    people: list[Person]
    voices: list[Voice]
    unplaced_seconds: int
    round: int
    has_audio: bool
    listen_again: bool = Field(
        description="The matcher disagreed with the first answer."
    )
    needs_key_consent: bool = Field(
        description="The OpenRouter key has no spending limit."
    )
    recheck: list[Recheck]
    stage: str
    steps: list[Step]
    progress: Progress | None
    passages: int | None
    error: str | None


class ReviewVideo(BaseModel):
    video_id: str
    url: str
    title: str
    channel: str | None
    published: str | None
    duration: float | None
    candidates: list[str]
    hosts: list[str] = Field(
        description="Likely hosts: named in the description, or the channel's usual."
    )
    mentioned: list[str]
    state: str
    job: Job | None


class Passage(BaseModel):
    """The longest passage named by voice for one MP, to check by ear."""

    name: str
    mp_id: int
    score: float
    start: float
    end: float
    text: str
    url: str


class AutoVideo(BaseModel):
    video_id: str
    title: str
    channel: str | None
    published: str | None
    loaded_at: str | None
    checked: bool
    needs_check: bool = Field(
        description="An MP named here was not yet confirmed often enough by a person."
    )
    passages: list[Passage]


class BatchVideo(BaseModel):
    video_id: str
    title: str
    state: str
    by_voice: bool
    stage: str
    progress: Progress | None
    error: str | None


class Batch(BaseModel):
    state: str
    count: int
    reason: str | None
    stopping: bool
    started_at: str
    finished_at: str | None
    videos: list[BatchVideo]


class Bulk(BaseModel):
    """Automatic naming in bulk: the last run, and what it named."""

    available: bool
    batch: Batch | None
    waiting: int
    most: int
    ready: int = Field(description="MPs with a long enough voice profile.")
    stopped_by: list[str] = Field(description="Videos where a name was wrong.")
    named: list[AutoVideo]


class BulkRun(BaseModel):
    count: int = Field(ge=1, le=bulk.MOST)


class Publish(BaseModel):
    """The last copy of the record to the public server."""

    state: str = Field(description="never, running, done or failed.")
    target: str | None = Field(description="PUBLISH_TARGET; none when it is not set.")
    problem: str | None
    started_at: str | None
    finished_at: str | None
    published_at: str | None
    lines: list[str]
    new: int = Field(description="Interviews added since the last publish.")
    unchecked: int = Field(description="Named by voice and not checked by ear.")


class RunningJob(BaseModel):
    name: str
    video_id: str | None
    pid: int
    memory: int = Field(description="Bytes, with the programs it started.")
    cpu: float = Field(description="Percent of one core; can pass 100.")
    seconds: int
    helpers: list[str]
    title: str = ""
    doing: str = Field(default="", description="The step a video is on.")
    waiting: bool = False
    percent: int | None = None
    step_seconds: int = 0
    warning: str | None = Field(default=None, description="Slow, or no progress.")
    can_stop: bool = False


class Container(BaseModel):
    name: str
    memory: int
    cpu: float


class OtherApp(BaseModel):
    name: str
    memory: int


class BulkState(BaseModel):
    running: bool
    stopping: bool
    done: int
    count: int


class MachineActivity(BaseModel):
    """What runs on this computer and the memory it takes."""

    total: int
    available: int
    swap: int
    cpu: float
    bulk: BulkState
    jobs: list[RunningJob]
    containers: list[Container]
    others: list[OtherApp]


class RecurringVoice(BaseModel):
    video_id: str
    voice: str
    label: str
    title: str
    seconds: int
    start: float


class Recurring(BaseModel):
    """A voice that is not an MP's and recurs across a channel's videos."""

    channel: str
    episodes: int
    seconds: int
    names: list[str]
    voices: list[RecurringVoice]


class Begin(BaseModel):
    link: str = Field(max_length=300)
    people: list[str] = Field(max_length=20)
    voices: int | None = Field(None, ge=1, le=10)


class Prepare(BaseModel):
    video_ids: list[str] = Field(min_length=1, max_length=20)


class Name(BaseModel):
    name: str = Field(max_length=80)


class Assignment(BaseModel):
    accepted: dict[str, str] = Field(default_factory=dict)
    voices: dict[str, int | None]
    allow_unlimited: bool = False


class Voices(BaseModel):
    voices: int = Field(ge=1, le=10)


class NoMp(BaseModel):
    note: str = Field("", max_length=300)


class HostVoice(BaseModel):
    video_id: str
    voice: str


class HostName(BaseModel):
    name: str = Field(max_length=80)
    voices: list[HostVoice] = Field(min_length=2, max_length=200)


# One change at a time: each reads job.json, decides and writes it back.
_CHANGE = threading.Lock()
_CACHE_LOCK = threading.Lock()
_archive: tuple[tuple, float, list[dict]] | None = None
_key: tuple[float, bool] | None = None


def available() -> bool:
    return (youtube.ROOT / interviews.PARTICIPANTS).exists()


def archive() -> list[dict]:
    """The harvested videos. Reading them opens every video's files, so the list
    is kept until a search adds to it, for an hour at most."""
    global _archive
    guesses = youtube.ROOT / interviews.PARTICIPANTS
    key = (str(guesses), guesses.stat().st_mtime)
    now = time.monotonic()
    with _CACHE_LOCK:
        if (
            _archive is not None
            and _archive[0] == key
            and now - _archive[1] <= ARCHIVE_SECONDS
        ):
            return _archive[2]
    loaded = interviews.harvested()
    with _CACHE_LOCK:
        _archive = (key, time.monotonic(), loaded)
        return _archive[2]


def key_is_unlimited() -> bool:
    """Whether the OpenRouter key has no spending limit, asked every ten minutes.
    When it cannot be told, the load itself asks again and stops."""
    global _key
    if not config.OPENROUTER_API_KEY:
        return False
    now = time.monotonic()
    with _CACHE_LOCK:
        if _key is not None and now - _key[0] <= KEY_SECONDS:
            return _key[1]
    try:
        unlimited = embed.key_limit(config.OPENROUTER_API_KEY) is None
    except Exception as exc:  # the provider: ask again the next time
        log.warning("OpenRouter key limit check failed: %s", exc)
        return False
    with _CACHE_LOCK:
        _key = (time.monotonic(), unlimited)
        return _key[1]


def summary(job: dict, harvested: dict | None = None) -> JobSummary:
    """A queued job has not read its video's page yet: the harvest knows its title."""
    known = harvested or {}
    return JobSummary(
        video_id=job["video_id"],
        title=job.get("title") or known.get("title") or job["url"],
        channel=job.get("channel") or known.get("channel"),
        published=job.get("published") or known.get("published"),
        stage=job.get("stage") or "",
        progress=job.get("progress"),
        state=job["state"],
        people=[p["name"] for p in job["participants"]],
        voices=sum(v["seconds"] >= profiles.MIN_VOICE for v in job.get("voices") or []),
        error=job.get("error"),
        names_saved=bool(job.get("draft_names")),
        recheck=bool(job.get("recheck")),
    )


def search_state() -> Search | None:
    job = youtube_new.current()
    if job is None:
        return None
    running = [k for k, s in (job.get("steps") or {}).items() if not s.get("finished")]
    return Search(
        state=job["state"],
        step=running[-1] if running else None,
        progress=job.get("progress"),
        finished_at=job.get("finished_at"),
        found=job.get("found", 0),
        added=job.get("added", 0),
        error=job.get("error"),
        additional_voters=job.get("additional_voters", []),
        cached_roster_as_of=job.get("cached_roster_as_of"),
        minutes_to_wait=youtube_new.minutes_to_wait(job),
    )


def match_of(row: dict | None, names: dict[int, str]) -> Match:
    row = row or {}
    pick = row.get("pick") or row.get("by_elimination")
    return Match(
        named=names.get(pick, str(pick)) if pick is not None else None,
        host=row["host"][0] if row.get("host") else None,
        closest=[(names.get(mp, str(mp)), score) for mp, score in row.get("top", [])],
    )


def job_view(job: dict, members: dict[str, int]) -> Job:
    names = {mp_id: name for name, mp_id in members.items()}
    matched = shadow.current(job)
    revealed = matched if matched and matched.get("revealed") else None
    assignment = job.get("draft_names") or job.get("assignment") or {}
    timed = job.get("steps") or {}
    steps = ("loading",) if "loading" in timed else PROCESSING
    reviewing = job["state"] == "review"
    return Job(
        has_answers=bool(assignment),
        people=job["participants"],
        voices=[
            Voice(
                voice=str(v["voice"]),
                label=v["label"],
                seconds=v["seconds"],
                share=v["share"],
                short=v["seconds"] < profiles.MIN_VOICE,
                first=v["first"],
                samples=v["samples"],
                person=assignment.get(str(v["voice"])),
                match=match_of(revealed["voices"].get(str(v["voice"])), names)
                if revealed
                else None,
            )
            for v in job.get("voices") or []
        ],
        unplaced_seconds=job.get("unplaced_seconds") or 0,
        round=job.get("round", 0),
        has_audio=(interviews.job_dir(job["video_id"]) / "audio.wav").exists(),
        listen_again=reviewing and revealed is not None,
        needs_key_consent=reviewing and key_is_unlimited(),
        recheck=job.get("recheck") or [],
        stage=job.get("stage") or "",
        steps=[
            Step(
                name=name,
                started=(timed.get(name) or {}).get("started"),
                finished=(timed.get(name) or {}).get("finished"),
            )
            for name in steps
        ],
        progress=job.get("progress"),
        passages=job.get("chunks"),
        error=job.get("error"),
    )


def suggestions(job: dict, members: dict[str, int]) -> dict[str, str]:
    matched = shadow.current(job)
    if (
        not matched
        or job.get("draft_names")
        or job.get("assignment")
        or matched.get("revealed")
    ):
        return {}
    if "suggestions" in matched:
        return matched["suggestions"]
    names = {mp: name for name, mp in members.items()}
    try:
        recurring = hosts.recurring_matches(job["video_id"])
    except (ImportError, OSError, ValueError, KeyError):
        log.exception("Recurring speaker comparison unavailable")
        recurring = {}
    offered = {}
    for item in job["voices"]:
        voice = str(item["voice"])
        row = matched["voices"].get(voice, {})
        if item["seconds"] < profiles.MIN_VOICE or row.get("short"):
            continue
        name = names.get(row.get("pick"))
        score = (row.get("top") or [[None, 0]])[0][1]
        if row.get("host"):
            name, score = row["host"]
        if voice in recurring and recurring[voice][1] > score:
            name = recurring[voice][0]
        if name:
            offered[voice] = name
    return offered


def accept_suggestions(job: dict, ask: Assignment, members: dict[str, int]) -> None:
    """Resolve newly confirmed people without changing existing participant indexes."""
    offered = (shadow.current(job) or {}).get("suggestions", {})
    people = list(job["participants"])
    validate_names(job, ask.voices)
    for voice, name in ask.accepted.items():
        if (
            offered.get(voice) != name
            or voice not in ask.voices
            or ask.voices[voice] is not None
        ):
            raise ValueError("the suggestion changed; reload the review")
        if name not in [p["name"] for p in people]:
            people.append(people_named(members, [name])[0])
        ask.voices[voice] = next(i for i, p in enumerate(people) if p["name"] == name)
    job["participants"] = people


def validate_names(job: dict, chosen: dict[str, int | None]) -> None:
    voices = {str(v["voice"]) for v in job.get("voices") or []}
    if set(chosen) != voices:
        raise ValueError("answer for every voice; one you do not know stays unnamed")
    if any(i is not None and not 0 <= i < len(job["participants"])
           for i in chosen.values()):  # fmt: skip
        raise ValueError("a voice was given to a person who is not on the list")


def submit(job: dict, chosen: dict[str, int | None], allow_unlimited: bool) -> None:
    """Only blind reviews need a second listen when the matcher disagrees."""
    validate_names(job, chosen)
    if key_is_unlimited() and not allow_unlimited:
        raise ValueError("confirm that a key without a spending limit may be used")
    matched = shadow.current(job)
    if not (matched and matched.get("suggestions")):
        shadow.first_answer(job, chosen)
    if (
        matched
        and not matched.get("suggestions")
        and not matched.get("revealed")
        and shadow.disagreements(job, chosen)
    ):
        interviews.update(job, shadow={**matched, "revealed": jobs.now()})
        return
    interviews.assign(job, chosen)
    interviews.update(job, state="loading", draft_names=None, stage="", error=None)
    interviews.launch(
        job["video_id"], "load", *(["--allow-unlimited"] if allow_unlimited else [])
    )


def people_named(members: dict[str, int], names: list[str]) -> list[dict]:
    """MPs by their roster name, anyone else as typed."""
    names = [" ".join(name.split()) for name in names]
    return interviews.participants(
        members,
        [n for n in names if n in members],
        [n for n in names if n not in members],
    )


def recurring() -> list[dict]:
    """Nothing where the voice store or its packages are missing."""
    try:
        return hosts.candidates()
    except ImportError:
        return []


def recurring_view(found: dict) -> Recurring:
    voices = []
    for v in found["voices"]:
        job = interviews.read_job(v["video_id"]) or {}
        voice = next(
            (x for x in job.get("voices") or [] if str(x["voice"]) == v["voice"]), {}
        )
        voices.append(
            RecurringVoice(
                **v,
                label=voice.get("label", v["voice"]),
                title=job.get("title") or v["video_id"],
                start=(voice.get("samples") or [{}])[0].get("start", 0),
            )
        )
    return Recurring(**{**found, "voices": voices})


def batch_view(run: dict, by_id: dict[str, dict], titles: dict[str, str]) -> Batch:
    ids = [*run["done"], *([run["current"]] if run.get("current") else [])]
    return Batch(
        state=run["state"],
        count=run["count"],
        reason=run.get("reason"),
        stopping=bulk.stop_file().exists(),
        started_at=run["started_at"],
        finished_at=run.get("finished_at"),
        videos=[
            BatchVideo(
                video_id=vid,
                title=job.get("title") or titles.get(vid) or vid,
                state=job["state"],
                by_voice=job.get("named_by") == auto.BY_VOICE,
                stage=job.get("stage") or "",
                progress=job.get("progress"),
                error=job.get("error"),
            )
            for vid in ids
            if (job := by_id.get(vid))
        ],
    )


def bulk_view(members: dict[str, int]) -> Bulk:
    found = interviews.all_jobs()
    ready = auto.ready_mps()
    confirmed = auto.confirmed_mps(found)
    run = bulk.record()
    videos = archive()
    states = interviews.review_states(videos)
    named = [
        job
        for job in found
        if job["state"] == "loaded" and job.get("named_by") == auto.BY_VOICE
    ]
    named.sort(key=lambda j: j.get("loaded_at") or "", reverse=True)
    return Bulk(
        available=True,
        batch=batch_view(
            run,
            {j["video_id"]: j for j in found},
            {v["video_id"]: v["title"] for v in videos},
        )
        if run
        else None,
        waiting=len(interviews.waiting(videos, states, members)),
        most=bulk.MOST,
        ready=len(ready),
        stopped_by=sorted({vid for vid, _ in auto.wrong_names(found, ready)}),
        named=[
            AutoVideo(
                video_id=job["video_id"],
                title=job.get("title") or job["url"],
                channel=job.get("channel"),
                published=job.get("published"),
                loaded_at=job.get("loaded_at"),
                checked=bool(job.get("auto_checked_at")),
                needs_check=auto.needs_check(job, confirmed),
                passages=auto.to_check(job),
            )
            for job in named
        ],
    )


def publish_view() -> Publish:
    target, problem = None, None
    try:
        target = publish.target()
    except ValueError as exc:
        problem = str(exc)
    last = publish.current() or {
        "state": "never",
        "started_at": None,
        "finished_at": None,
        "published_at": None,
        "lines": [],
    }
    loaded = [j for j in interviews.all_jobs() if j["state"] == "loaded"]
    since = last["published_at"] or ""
    confirmed = auto.confirmed_mps(loaded)
    return Publish(
        **last,
        target=target,
        problem=problem,
        new=sum((j.get("loaded_at") or "") > since for j in loaded),
        unchecked=sum(auto.needs_check(j, confirmed) for j in loaded),
    )


def router(connection) -> APIRouter:
    Conn = Annotated[psycopg.Connection, Depends(connection)]
    api = APIRouter(prefix="/api")

    @api.get("/interviews")
    def get_interviews(conn: Conn) -> list[Interview]:
        """The reviewed interviews, newest first."""
        rows = conn.cursor(row_factory=dict_row).execute(INTERVIEWS)
        return [Interview(**interview(row)) for row in rows]

    def operator(
        conn: Conn,
        session: Annotated[
            str | None, Cookie(alias=accounts.SESSION, include_in_schema=False)
        ] = None,
    ) -> None:
        if not accounts.is_admin(conn, session):
            raise HTTPException(403, "admin_only")

    def reviewer(
        conn: Conn,
        session: Annotated[
            str | None, Cookie(alias=accounts.SESSION, include_in_schema=False)
        ] = None,
    ) -> bool:
        user = accounts.signed_in(conn, session)
        if user and user.email in accounts.ADMIN_EMAILS:
            return True
        if not user or not user.is_reviewer:
            raise HTTPException(403, "reviewer_only")
        return False

    Operator = Annotated[bool, Depends(reviewer)]

    def with_archive() -> None:
        if not available():
            raise HTTPException(404, "The recordings are not on this computer.")

    admin = APIRouter(prefix="/admin/interviews", dependencies=[Depends(operator)])
    review = APIRouter(dependencies=[Depends(with_archive)])

    naming = APIRouter(prefix="/admin/interviews", dependencies=[Depends(reviewer)])
    prepared = APIRouter(dependencies=[Depends(with_archive)])

    def view(conn, video_id: str) -> ReviewVideo:
        members = interviews.roster(conn)
        video = next((v for v in archive() if v["video_id"] == video_id), None)
        job = interviews.read_job(video_id)
        if job is None and video is None:
            raise HTTPException(404, "No such video.")
        if job:
            job = jobs.refresh(job)
            state = job["state"]
        else:
            state = interviews.review_states([video])[video_id]
        shown = {**(video or {"candidates": [], "mentioned": []})}
        for field in ("title", "channel", "published", "duration", "url", "video_id"):
            shown[field] = (job or {}).get(field) or shown.get(field)
        shown["title"] = shown["title"] or video_id
        shown["hosts"] = interviews.hosts_of(shown, members)
        return ReviewVideo(
            **{k: v for k, v in shown.items() if k in ReviewVideo.model_fields},
            state=state,
            job=job_view(job, members) if job else None,
        )

    def in_state(video_id: str, *states: str) -> dict:
        job = interviews.read_job(video_id)
        if job is None:
            raise HTTPException(404, "No such video.")
        job = jobs.refresh(job)
        if job["state"] not in states:
            raise HTTPException(
                409, f"The video is now in another state: {job['state']}."
            )
        return job

    def change(action) -> None:
        """Run one change; what the pipeline refuses, the page shows."""
        with _CHANGE:
            try:
                action()
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc

    @admin.get("/voice-coverage")
    def coverage(conn: Conn, response: Response) -> VoiceCoverage | None:
        """Local voice coverage for the administrator, independent of site traffic."""
        response.headers["Cache-Control"] = "private, no-store"
        if not (profiles.STORE / "samples" / "sittings").is_dir():
            return None
        report = voice_coverage(interviews.roster(conn), interviews.all_jobs())
        ended = {
            row[0]
            for row in conn.execute("SELECT id FROM mps WHERE date_to < CURRENT_DATE")
        }
        for member in report.members:
            member.mandate_ended = member.mp_id in ended
        return report

    @naming.get("")
    def overview(conn: Conn, response: Response, full: Operator) -> Overview:
        """Where every video stands; asked again while something is running."""
        response.headers["Cache-Control"] = "no-store"
        if not available():
            return Overview(
                available=False, states={}, jobs=[], search=None, tally=None, mps=[]
            )
        found = interviews.all_jobs()
        if not full:
            return Overview(
                available=True,
                states={},
                search=None,
                tally=None,
                jobs=[summary(j) for j in found if j["state"] == "review"],
                mps=list(interviews.roster(conn)),
            )
        tests = shadow.tally(found)
        videos = archive()
        by_id = {v["video_id"]: v for v in videos}
        return Overview(
            available=True,
            states=interviews.review_states(videos),
            jobs=[summary(job, by_id.get(job["video_id"])) for job in found],
            search=search_state(),
            tally=Tally(run=tests["run"], bar=tests["bar"]),
            mps=list(interviews.roster(conn)),
        )

    @review.get("/videos")
    def videos() -> list[ArchiveVideo]:
        """Every harvested video: those naming an MP first, newest first."""
        return [ArchiveVideo(**v) for v in archive()]

    @review.post("/videos", status_code=202)
    def begin(ask: Begin, conn: Conn) -> dict[str, str]:
        """Prepare one video with the people said to speak in it."""
        members = interviews.roster(conn)
        started = {}

        def act():
            people = people_named(members, ask.people)
            started.update(interviews.start(ask.link, people, voices=ask.voices))

        change(act)
        return {"video_id": started["video_id"]}

    @review.post("/prepare", status_code=202)
    def prepare(ask: Prepare, conn: Conn) -> dict[str, int]:
        """Prepare waiting videos with the MPs their metadata names. They are a
        guess; the reviewer corrects them."""
        members = interviews.roster(conn)
        found = archive()
        chosen = [v for v in found if v["video_id"] in ask.video_ids]
        count = 0

        def act():
            nonlocal count
            states = interviews.review_states(chosen)
            for video in interviews.waiting(chosen, states, members):
                interviews.prepare(video, members)
                count += 1

        change(act)
        return {"started": count}

    @review.post("/search", status_code=202)
    def search() -> dict[str, str]:
        """Look for new videos on YouTube, at most once an hour."""
        change(youtube_new.start)
        return {"state": "queued"}

    @admin.get("/bulk")
    def get_bulk(conn: Conn, response: Response) -> Bulk:
        """The last bulk run, and the interviews named by voice."""
        response.headers["Cache-Control"] = "no-store"
        if not available():
            return Bulk(available=False, batch=None, waiting=0, most=bulk.MOST,
                        ready=0, stopped_by=[], named=[])  # fmt: skip
        return bulk_view(interviews.roster(conn))

    @review.post("/bulk", status_code=202)
    def start_bulk(ask: BulkRun) -> dict[str, str]:
        """Prepare the next waiting videos, newest first, whoever appears."""

        def act():
            if auto.stopped_by():
                raise ValueError("a name was wrong; settle that first")
            bulk.start(ask.count)

        change(act)
        return {"state": "queued"}

    @review.delete("/bulk", status_code=204)
    def stop_bulk(now: bool = False) -> None:
        """End the run after the video it is on, or at once."""
        change(activity.stop_bulk_now if now else bulk.ask_to_stop)

    @review.get("/publish")
    def get_publish(response: Response) -> Publish:
        """How the last publish went, and what has been added since."""
        response.headers["Cache-Control"] = "no-store"
        return publish_view()

    @review.post("/publish", status_code=202)
    def start_publish() -> dict[str, str]:
        """Send the whole record to the public server named in .env."""
        change(publish.start)
        return {"state": "running"}

    @review.get("/activity")
    def get_activity(response: Response) -> MachineActivity:
        """The jobs running on this computer and the memory they take."""
        response.headers["Cache-Control"] = "no-store"
        return MachineActivity(**activity.look())

    @review.get("/server")
    def get_server(response: Response) -> dict[str, str]:
        """Which start of the local server this is."""
        response.headers["Cache-Control"] = "no-store"
        return {"started": restart.STARTED}

    @review.post("/server/restart", status_code=202)
    def restart_server(after: BackgroundTasks) -> dict[str, str]:
        """Start the local server again, with the new code and .env."""
        change(restart.check)
        after.add_task(restart.stop)
        return {"started": restart.STARTED}

    @review.post("/{video_id}/auto-right", status_code=204)
    def auto_right(video_id: VideoId) -> None:
        """A person listened and agrees with the names given by voice."""
        change(lambda: auto.mark_right(in_state(video_id, "loaded")))

    @review.post("/{video_id}/auto-wrong", status_code=204)
    def auto_wrong(video_id: VideoId) -> None:
        """A name given by voice is wrong: take it out and stop naming."""
        change(lambda: auto.mark_wrong(in_state(video_id, "loaded")))

    @review.get("/recurring")
    def get_recurring() -> list[Recurring]:
        """Voices that keep coming back on a channel: most likely its hosts."""
        return [recurring_view(found) for found in recurring()]

    @review.post("/recurring")
    def name_recurring(ask: HostName, conn: Conn) -> dict[str, str]:
        """A person listened and names the recurring voice once."""
        members = interviews.roster(conn)
        wanted = {(v.video_id, v.voice) for v in ask.voices}
        kind = ""

        def act():
            nonlocal kind
            if len({video for video, _ in wanted}) < 2:
                raise ValueError("choose the same person's voice in two videos or more")
            for found in recurring():
                kept = [v for v in found["voices"]
                        if (v["video_id"], v["voice"]) in wanted]  # fmt: skip
                if len(kept) == len(wanted):
                    kind = hosts.confirm({**found, "voices": kept}, ask.name, members)
                    return
            raise ValueError("these voices are no longer offered together")

        change(act)
        return {"kind": kind}

    @prepared.get("/{video_id}")
    def get_video(
        video_id: VideoId, conn: Conn, response: Response, full: Operator
    ) -> ReviewVideo:
        """One video and, once it is started, its voices."""
        response.headers["Cache-Control"] = "no-store"
        if not full:
            in_state(video_id, "review")
        return view(conn, video_id)

    @prepared.get("/{video_id}/clip", response_class=Response)
    def clip(
        full: Operator,
        video_id: VideoId,
        start: Annotated[float, Query(ge=0, le=86400)],
        end: Annotated[float, Query(ge=0, le=86400)],
    ) -> Response:
        """A few seconds of a voice, while the recording is kept."""
        if not full:
            in_state(video_id, "review")
        if end <= start:
            raise HTTPException(422, "end must be greater than start")
        wav = interviews.job_dir(video_id) / "audio.wav"
        try:
            sound = interviews.clip_bytes(wav, start, min(end, start + CLIP_SECONDS))
        except FileNotFoundError as exc:
            raise HTTPException(404, "The recording is gone.") from exc
        return Response(
            sound, media_type="audio/wav", headers={"Cache-Control": "private"}
        )

    @prepared.post("/{video_id}/people")
    def add_person(video_id: VideoId, ask: Name, conn: Conn) -> ReviewVideo:
        """Name one more person who speaks, such as the host."""
        members = interviews.roster(conn)

        def act():
            job = in_state(video_id, "review")
            interviews.add_participant(job, members, " ".join(ask.name.split()))

        change(act)
        return view(conn, video_id)

    @prepared.post("/{video_id}/names", status_code=204)
    def save_names(video_id: VideoId, ask: Assignment):
        """Save proposed names for the operator without loading the interview."""

        def act():
            job = in_state(video_id, "review")
            validate_names(job, ask.voices)
            interviews.update(job, draft_names=ask.voices)

        change(act)

    @review.post("/{video_id}/suggestions")
    def suggest(video_id: VideoId, conn: Conn, response: Response) -> dict[str, str]:
        """Record exposure before showing suggestions. Never assign a voice here."""
        response.headers["Cache-Control"] = "no-store"
        offered = {}

        def act():
            job = in_state(video_id, "review")
            offered.update(suggestions(job, interviews.roster(conn)))
            if offered and "suggestions" not in job["shadow"]:
                interviews.update(
                    job,
                    shadow={**job["shadow"], "blind": False, "suggestions": offered},
                )

        change(act)
        return offered

    @review.post("/{video_id}/voices")
    def assign(video_id: VideoId, ask: Assignment, conn: Conn) -> ReviewVideo:
        """Say who each voice is. Loads the interview, unless the matcher
        disagrees with a first answer: then its answer is shown."""

        def act():
            job = in_state(video_id, "review")
            if ask.accepted:
                accept_suggestions(job, ask, interviews.roster(conn))
            submit(job, ask.voices, ask.allow_unlimited)

        change(act)
        return view(conn, video_id)

    @review.post("/{video_id}/separate")
    def separate(video_id: VideoId, ask: Voices, conn: Conn) -> ReviewVideo:
        """Split the recording again into a given number of voices."""
        change(lambda: interviews.separate_again(video_id, ask.voices))
        return view(conn, video_id)

    @review.post("/{video_id}/retry")
    def retry(video_id: VideoId, conn: Conn) -> ReviewVideo:
        def act():
            job = in_state(video_id, "failed")
            interviews.start(
                job["url"], job["participants"], voices=job.get("voices_expected")
            )

        change(act)
        return view(conn, video_id)

    @review.post("/{video_id}/unload")
    def unload(video_id: VideoId, conn: Conn) -> ReviewVideo:
        """Take an interview out of the knowledge base, to be reviewed again."""

        def act():
            in_state(video_id, "loaded")
            interviews.remove(video_id)

        change(act)
        return view(conn, video_id)

    @review.delete("/{video_id}", status_code=204)
    def forget(video_id: VideoId) -> None:
        """Delete a job that is neither running nor loaded, with its recording. The
        video is skipped from then on: no run prepares it again."""
        change(lambda: interviews.skip(video_id))

    @review.post("/{video_id}/stop", status_code=204)
    def stop_video(video_id: VideoId) -> None:
        """End the work on a video that is slow or stuck. A bulk run goes on."""
        change(lambda: activity.stop(video_id))

    @review.delete("/{video_id}/skipped", status_code=204)
    def unskip(video_id: VideoId) -> None:
        """Let a skipped video be prepared again."""
        change(lambda: interviews.unskip(video_id))

    @review.put("/{video_id}/no-mp", status_code=204)
    def mark_no_mp(video_id: VideoId, ask: NoMp) -> None:
        """Record that no MP speaks in the video."""
        change(lambda: interviews.mark_no_mp(video_id, ask.note))

    @review.delete("/{video_id}/no-mp", status_code=204)
    def unmark_no_mp(video_id: VideoId) -> None:
        change(lambda: interviews.unmark_no_mp(video_id))

    admin.include_router(review)
    api.include_router(admin)
    naming.include_router(prepared)
    api.include_router(naming)
    return api
