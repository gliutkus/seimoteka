"""Routes: conversations, a turn streamed as server-sent events, one turn by its
link, a conversation as a download, and what the record holds.

A conversation lives in Postgres (conversations, conversation_turns). The browser
sends only the new question; the earlier turns and what their tools resolved are
read here, so nothing the browser sends can pose as an earlier answer. The
agent, its tools and its answer checks are rag.agent's, unchanged: only text that
passed the checks is ever sent.

A turn is answered in a thread of its own, with its own database connection, and
the stream only reads what that thread sends. A browser that disconnects ends the
stream, not the turn: it is finished and saved, with its cost.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import sys
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractContextManager, asynccontextmanager, contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Literal, NamedTuple
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import psycopg
from fastapi import Cookie, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.sse import EventSourceResponse
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from ingest.config import CHAT_MODEL, DATABASE_URL
from rag import agent as bot
from rag import conversation, embed, injection, support, trace, turnlog

from . import (
    accounts,
    counters,
    interviews,
    limits,
    pages,
    parties,
    projects,
    promises,
    restart,
    stats,
)
from .events import EVENT, Event, Failed, Source, Sources, TurnStarted, Usage

log = logging.getLogger(__name__)

# The built web app (`npm run build` in web/), served at / when it is there.
WEB_BUILD = Path(__file__).resolve().parent.parent / "web" / "dist"
SITE_DATA = os.getenv("SITE_DATA")
# What the browser is told when a turn fails; the details stay in the database.
PUBLIC_ERROR = "Nepavyko atsakyti. Bandykite dar kartą."
# Events kept with a turn. A preview only stands in for the answer while it is
# written, and the answer and an error have columns of their own.
NOT_KEPT = {"preview", "answer", "turn", "error", "sources"}

# How long a stopping server waits for the turns still being answered. The
# container is given a little longer (deploy/compose.yml).
SHUTDOWN_SECONDS = 60

Runner = Callable[[psycopg.Connection, list[dict], str, dict], Iterator[dict]]
Connect = Callable[[], AbstractContextManager[psycopg.Connection]]

_ANSWERING: set[threading.Thread] = set()

_POOL: ConnectionPool | None = None
_POOL_LOCK = threading.Lock()


class _MaterializedResult:
    """Query result buffered in memory so the pooled connection returns immediately."""

    def __init__(self, rows: list, description, rowcount: int):
        self._rows = rows
        self._index = 0
        self.description = description
        self.rowcount = rowcount

    def fetchall(self) -> list:
        rest = self._rows[self._index :]
        self._index = len(self._rows)
        return rest

    def fetchone(self):
        if self._index >= len(self._rows):
            return None
        row = self._rows[self._index]
        self._index += 1
        return row

    def __iter__(self):
        return iter(self.fetchall())


class _BorrowCursor:
    def __init__(self, proxy: _BorrowConn, row_factory=None):
        self._proxy = proxy
        self._row_factory = row_factory

    def execute(self, sql: str, params=None) -> _MaterializedResult:
        return self._proxy._run(sql, params, self._row_factory)


class _BorrowConn:
    """Pool-backed connection proxy: checks out a physical connection only for the
    duration of each statement or explicit transaction(), so long SSE streams,
    SMTP sends, and OAuth HTTP calls never hold scarce pool slots."""

    def __init__(self, pool_fn: Callable[[], ConnectionPool]):
        self._pool_fn = pool_fn
        self._local = threading.local()

    def _run(self, sql: str, params=None, row_factory=None) -> _MaterializedResult:
        active = getattr(self._local, "tx_conn", None)
        if active is not None:
            cur = (
                active.cursor(row_factory=row_factory)
                if row_factory is not None
                else active.cursor()
            )
            with cur:
                cur.execute(sql, params)
                rows = cur.fetchall() if cur.description is not None else []
                return _MaterializedResult(rows, cur.description, cur.rowcount)
        with self._pool_fn().connection() as conn:
            cur = (
                conn.cursor(row_factory=row_factory)
                if row_factory is not None
                else conn.cursor()
            )
            with cur:
                cur.execute(sql, params)
                rows = cur.fetchall() if cur.description is not None else []
                return _MaterializedResult(rows, cur.description, cur.rowcount)

    def execute(self, sql: str, params=None) -> _MaterializedResult:
        return self._run(sql, params)

    def cursor(self, row_factory=None) -> _BorrowCursor:
        return _BorrowCursor(self, row_factory=row_factory)

    @contextmanager
    def transaction(self):
        if getattr(self._local, "tx_conn", None) is not None:
            with self._local.tx_conn.transaction():
                yield
            return
        with self._pool_fn().connection() as conn:
            self._local.tx_conn = conn
            try:
                with conn.transaction():
                    yield
            finally:
                self._local.tx_conn = None


def _db_pool() -> ConnectionPool:
    global _POOL
    with _POOL_LOCK:
        if _POOL is None:
            _POOL = ConnectionPool(
                DATABASE_URL,
                min_size=2,
                max_size=32,
                max_lifetime=1800,
                max_idle=300,
                check=ConnectionPool.check_connection,
                kwargs={"autocommit": True},
                open=True,
            )
        return _POOL


def _close_pool() -> None:
    global _POOL
    with _POOL_LOCK:
        if _POOL is not None:
            _POOL.close()
            _POOL = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if "pytest" not in sys.modules:
        threading.Thread(target=injection.loaded, daemon=True).start()
        if embed.local_available():
            threading.Thread(target=embed.warmup_local, daemon=True).start()
    try:
        yield
    finally:
        # Turns whose browser left are still to be saved, which needs the pool.
        deadline = time.monotonic() + SHUTDOWN_SECONDS
        for thread in list(_ANSWERING):
            thread.join(max(0.0, deadline - time.monotonic()))
        _close_pool()
        restart.again()


app = FastAPI(
    title="Seimoteka",
    summary="Questions about the Lithuanian Seimas, answered from its record.",
    lifespan=lifespan,
)


_MUTATING = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_CSP = (
    "default-src 'self'; "
    "img-src 'self' data: https:; "
    "media-src 'self' blob:; "
    "style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; "
    "connect-src 'self'; "
    # The welcome video, and the operator's checks (?p=bulk).
    "frame-src https://www.youtube-nocookie.com; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)


def _same_origin(origin: str, request: Request) -> bool:
    parsed = urlsplit(origin)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    allowed = {urlsplit(accounts.PUBLIC_URL).netloc}
    if host := request.headers.get("host"):
        allowed.add(host)
    return parsed.netloc in allowed


@app.middleware("http")
async def security_headers(request: Request, call_next):
    if request.method in _MUTATING and request.url.path.startswith("/api/"):
        sec_site = request.headers.get("sec-fetch-site", "").lower()
        origin = request.headers.get("origin")
        if sec_site == "cross-site" or (origin and not _same_origin(origin, request)):
            return JSONResponse({"detail": "cross_site_request"}, status_code=403)
    response = await call_next(request)
    response.headers.setdefault("Content-Security-Policy", _CSP)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
    )
    return response


# ------------------------------------------------------------------ dependencies


@contextmanager
def borrowed() -> Iterator[psycopg.Connection]:
    """Pool-backed connection proxy: borrows a physical connection only while
    executing SQL or inside an explicit transaction(), never across SSE streams
    or outbound network I/O."""
    yield _BorrowConn(_db_pool)  # type: ignore[misc]


def connections() -> Connect:
    """Where connections come from: a request and a turn's thread each take their
    own. Rows are tuples, as rag expects; the API's own queries ask for dicts."""
    return borrowed


def connection(
    connect: Annotated[Connect, Depends(connections)],
) -> Iterator[psycopg.Connection]:
    with connect() as conn:
        yield conn


def runner() -> Runner:
    """How a turn is answered: rag.agent.turn with the chat model. Tests replace
    it with a scripted model."""

    def run(conn, history, question, resolved):
        return bot.turn(
            conn,
            history,
            question,
            model=bot.build_model(),
            fallback=bot.fallback_model(),
            stream_answers=True,
            resolved=resolved,
            checker=support.checker(),
        )

    return run


# Given back before the response is sent: a streamed turn does not hold it.
Conn = Annotated[psycopg.Connection, Depends(connection, scope="function")]


def counted(kind: str, name: str) -> None:
    """Count something outside a route, where nothing is injected."""
    try:
        with app.dependency_overrides.get(connections, connections)()() as conn:
            counters.add(conn, kind, name)
    except Exception:  # no connection: the answer matters more than the count
        log.exception("%s %s was not counted", kind, name)


# Both are plain functions, so they run in a worker thread, not on the event loop.
@app.exception_handler(limits.Refused)
def refused(_request: Request, exc: limits.Refused) -> JSONResponse:
    counted("refused", str(exc.detail))
    return JSONResponse({"detail": exc.detail}, exc.status_code, exc.headers)


@app.exception_handler(Exception)
def broke(request: Request, exc: Exception) -> PlainTextResponse:
    # Without a database there is nowhere to count, and waiting for one takes long.
    if not isinstance(exc, psycopg.OperationalError):
        route = getattr(request.scope.get("route"), "path", "unknown")
        counted("error", f"api:{route}")
    return PlainTextResponse("Internal Server Error", 500)


# ------------------------------------------------------------------ storage


class TurnView(BaseModel):
    id: UUID
    asked_at: datetime
    question: str
    answer: str
    error: str | None = Field(
        description="A fixed message when the turn failed; null otherwise."
    )
    events: list[Event]
    usage: Usage | None
    sources: list[Source]


class ConversationView(BaseModel):
    id: UUID
    created_at: datetime
    turns: list[TurnView]


class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=bot.MAX_QUESTION)


class Meta(BaseModel):
    model: str
    max_question: int
    retention_days: int | None = Field(
        description="Days after which questions are deleted (api/retention.py), "
        "as set for this deployment; null when none is set."
    )
    last_vote: date | None
    votes: int
    passages: int


TURN_COLUMNS = "id, asked_at, question, answer, error, events, usage"


def dicts(conn, sql: str, params: tuple = ()) -> list[dict]:
    return conn.cursor(row_factory=dict_row).execute(sql, params).fetchall()


def one(conn, sql: str, params: tuple = ()) -> dict | None:
    found = dicts(conn, sql, params)
    return found[0] if found else None


def conversation_exists(conn, conversation_id: UUID) -> bool:
    found = one(conn, "SELECT 1 FROM conversations WHERE id = %s", (conversation_id,))
    return found is not None


def stored_turns(conn, conversation_id: UUID) -> list[dict]:
    return dicts(
        conn,
        f"SELECT {TURN_COLUMNS} FROM conversation_turns "
        "WHERE conversation_id = %s ORDER BY asked_at, id",
        (conversation_id,),
    )


def view(row: dict) -> TurnView:
    """A stored turn as the browser sees it: a failure as the fixed message."""
    return TurnView(
        id=row["id"],
        asked_at=row["asked_at"],
        question=row["question"],
        answer=row["answer"],
        error=PUBLIC_ERROR if row["error"] else None,
        events=row["events"],
        usage=row["usage"] or None,
        sources=found(row["events"]),
    )


def found(events: list[dict]) -> list[Source]:
    return [
        Source(url=url, label=label)
        for url, label in conversation.sources(events).items()
    ]


def save_turn(conn, conversation_id: UUID, turn_id: UUID, turn: dict, ms: int):
    conn.execute(
        "INSERT INTO conversation_turns (id, conversation_id, question, answer, "
        "error, events, usage, latency_ms) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            turn_id,
            conversation_id,
            turn["question"],
            turn["answer"],
            turn["error"],
            Jsonb(turn["events"]),
            Jsonb(turn["usage"]),
            ms,
        ),
    )


# ------------------------------------------------------------------ routes


def address(request: Request) -> str:
    """The client's address, for the limits only; never stored. Behind a proxy,
    uvicorn's --proxy-headers sets it from X-Forwarded-For. An IPv6 customer gets a
    whole /64 network, so the network is the address."""
    if not request.client:
        return "unknown"
    try:
        ip = ipaddress.ip_address(request.client.host)
    except ValueError:
        return request.client.host
    if ip.version == 4:
        return str(ip)
    if ip.ipv4_mapped:
        return str(ip.ipv4_mapped)
    return str(ipaddress.ip_network((int(ip), 64), strict=False))


def session_user(
    conn: Conn,
    session: Annotated[
        str | None, Cookie(alias=accounts.SESSION, include_in_schema=False)
    ] = None,
) -> accounts.SessionAccount | None:
    """The signed-in user once per request, reused by both admin and asker."""
    return accounts.signed_in(conn, session)


SessionUser = Annotated[accounts.SessionAccount | None, Depends(session_user)]


def admin(user: SessionUser) -> bool:
    """Whether the operator is asking: the limits below do not apply to them. The
    OpenRouter key's own credit limit still does."""
    return user is not None and user.email in accounts.ADMIN_EMAILS


Admin = Annotated[bool, Depends(admin)]


@app.post("/api/conversations", status_code=201)
def new_conversation(
    conn: Conn, request: Request, admin: Admin, user: SessionUser
) -> ConversationView:
    if not admin and not (user and user.is_reviewer):
        limits.per_address(limits.conversations, address(request))
    row = one(conn, "INSERT INTO conversations DEFAULT VALUES RETURNING id, created_at")
    return ConversationView(**row, turns=[])


@app.get("/api/conversations/{conversation_id}")
def get_conversation(conversation_id: UUID, conn: Conn) -> ConversationView:
    row = one(
        conn,
        "SELECT id, created_at FROM conversations WHERE id = %s",
        (conversation_id,),
    )
    if row is None:
        raise HTTPException(404, "No such conversation.")
    turns = [view(t) for t in stored_turns(conn, conversation_id)]
    return ConversationView(**row, turns=turns)


class Feed:
    """A turn's events, from its thread to the stream on the server's event loop.
    Waiting for the next one holds no worker thread, however many streams are open."""

    def __init__(self, loop: asyncio.AbstractEventLoop):
        self.loop = loop
        self.queue: asyncio.Queue[Event | None] = asyncio.Queue()

    def put(self, event: Event | None) -> None:
        try:
            self.loop.call_soon_threadsafe(self.queue.put_nowait, event)
        except RuntimeError:  # the server has stopped: the turn is still saved
            log.debug("an event came after the event loop closed")


async def feed() -> Feed:
    return Feed(asyncio.get_running_loop())


class Claim:
    """A conversation held for one turn. Once a turn's thread has it (`kept`), the
    thread releases it, not the request."""

    kept = False


def answering(conversation_id: UUID) -> Iterator[Claim]:
    """One turn at a time in a conversation, held until the turn ends."""
    limits.claim(conversation_id)
    claim = Claim()
    try:
        yield claim
    finally:
        if not claim.kept:
            limits.release(conversation_id)


def asked(
    conversation_id: UUID,
    ask: Ask,
    _claim: Annotated[Claim, Depends(answering)],
    conn: Conn,
    request: Request,
    admin: Admin,
    user: SessionUser,
) -> str:
    """The question, cleaned, for a conversation that exists, within the limits
    (api/limits.py). Checked before the stream starts, so a refused request gets
    a status code, not an event, and costs nothing."""
    if not conversation_exists(conn, conversation_id):
        raise HTTPException(404, "No such conversation.")
    try:
        question = bot.clean_question(ask.question)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if admin:
        return question
    if user and user.is_reviewer:
        limits.daily_cost(conn, conversation_id)
        return question
    turns = one(
        conn,
        "SELECT count(*) AS n FROM conversation_turns WHERE conversation_id = %s",
        (conversation_id,),
    )
    limits.per_conversation(turns["n"])
    limits.daily_cost(conn, conversation_id)
    limits.per_address(limits.questions, address(request))
    return question


class Asker(NamedTuple):
    """What to give back when the question fails."""

    visitor: str | None  # the cookie's token, when it used up a free question
    address: str | None  # counted in the hourly limit; null for the operator


def sanitize_event(raw: dict) -> dict:
    """Strip raw exception strings from public events; details stay in server logs."""
    kind = raw.get("type")
    if kind == "plan_error":
        log.warning("planner failed: %s", raw.get("error"))
        return {"type": "plan_error", "error": "plan_failed"}
    if kind == "ungrounded" and raw.get("errors"):
        return {"type": "ungrounded", "errors": []}
    return raw


def start_turn(
    conversation_id: UUID,
    question: Annotated[str, Depends(asked)],
    claim: Annotated[Claim, Depends(answering)],
    conn: Conn,
    connect: Annotated[Connect, Depends(connections)],
    run: Annotated[Runner, Depends(runner)],
    events: Annotated[Feed, Depends(feed)],
    request: Request,
    response: Response,
    user: SessionUser,
    is_admin: Admin,
    visitor: Annotated[
        str | None, Cookie(alias=accounts.VISITOR, include_in_schema=False)
    ] = None,
) -> Feed:
    """Start answering, and return the feed its events arrive on, None last. The
    conversation is claimed until the turn has ended, whoever is still reading.
    Someone not signed in uses up a free question (api/accounts.py), or gets a 401;
    that is the last check, so a question refused for another reason uses up none."""
    addr = address(request)
    who = Asker(None, None if is_admin or (user and user.is_reviewer) else addr)
    thread = None
    try:
        if accounts.limited() and user is None:
            token = accounts.take_free_question(conn, response, visitor, addr)
            who = who._replace(visitor=token)
        thread = threading.Thread(
            target=answer_turn,
            args=(connect, run, conversation_id, question, who, events),
            daemon=True,
        )
        _ANSWERING.add(thread)
        thread.start()
    except BaseException:
        _ANSWERING.discard(thread)
        give_back(conn, who)
        raise
    claim.kept = True  # the thread releases it
    return events


def give_back(conn, who: Asker) -> None:
    """A question that failed uses up nothing."""
    if who.address:
        limits.questions.refund(who.address)
    accounts.give_back(conn, who.visitor, who.address)


def answer_turn(
    connect: Connect,
    run: Runner,
    conversation_id: UUID,
    question: str,
    who: Asker,
    events: Feed,
) -> None:
    """A turn's thread: answers, saves, and only then lets the conversation go and
    sends the last event, so whoever reads that event can ask again at once."""
    last: Event = Failed(message=PUBLIC_ERROR)
    try:
        with connect() as conn:
            answered = finish_turn(conn, run, conversation_id, question, events)
        if answered is not None:
            last = answered
    except Exception:  # no connection, or the turn could not be saved
        log.exception("a turn of conversation %s was lost", conversation_id)
    finally:
        if isinstance(last, Failed):
            try:
                with connect() as conn:
                    give_back(conn, who)
            except Exception:
                log.exception("failed to give a question back")
        limits.release(conversation_id)
        events.put(last)
        events.put(None)
        _ANSWERING.discard(threading.current_thread())


def finish_turn(
    conn, run: Runner, conversation_id: UUID, question: str, events: Feed
) -> Event | None:
    """Answer the question, sending each event, and save the turn. Returns the event
    that ends it, or None when it failed."""
    turn = {"question": question, "answer": "", "events": [], "usage": {}}
    turn["error"] = None
    turn_id = uuid4()
    started = time.monotonic()
    # What the models have cost so far, for a turn that fails before its answer. The
    # thread is this turn's own, so nothing else sees the value.
    spent = bot.new_usage()
    bot.TURN_USAGE.set(spent)
    events.put(TurnStarted(id=turn_id))
    steps: list[dict] = []
    try:
        with trace.collecting() as steps:
            earlier = stored_turns(conn, conversation_id)
            for raw in run(
                conn,
                conversation.history(earlier),
                question,
                conversation.resolved(earlier),
            ):
                event = EVENT.validate_python(sanitize_event(raw))
                if raw["type"] == "answer":
                    turn["answer"], turn["usage"] = raw["text"], raw["usage"]
                elif raw["type"] not in NOT_KEPT:
                    turn["events"].append(event.model_dump(mode="json"))
                events.put(event)
    except Exception as exc:  # the model provider, the network, the database
        log.exception("turn %s failed", turn_id)
        turn["answer"] = ""
        turn["error"] = f"{type(exc).__name__}: {exc}"
    if not turn["usage"] and spent["model_calls"] > 0:
        turn["usage"] = spent
    ms = round((time.monotonic() - started) * 1000)
    try:
        save_turn(conn, conversation_id, turn_id, turn, ms)
    finally:
        # Logged however the turn ended, also when it could not be saved.
        try:
            turnlog.log_turn(
                conn,
                question,
                turn["events"],
                turn["usage"],
                ms,
                error=turn["error"],
                steps=steps,
            )
        except Exception:  # the log is for the operator, not for this turn
            log.exception("failed to log turn %s", turn_id)
    if turn["error"]:
        return None
    return Sources(items=found(turn["events"]))


@app.post(
    "/api/conversations/{conversation_id}/turns",
    response_class=EventSourceResponse,
)
async def ask_question(
    events: Annotated[Feed, Depends(start_turn)],
) -> AsyncIterator[Event]:
    """Answer a question in a conversation, as server-sent events: "turn" first,
    then the agent's events as they happen, then "answer" and "sources" (or
    "error"). The turn is saved before the last event, and also when nobody reads
    the stream to its end."""
    while (event := await events.queue.get()) is not None:
        yield event


@app.get("/api/turns/{turn_id}")
def get_turn(turn_id: UUID, conn: Conn) -> TurnView:
    """One answer, for its link. The rest of its conversation is not shown."""
    row = one(
        conn, f"SELECT {TURN_COLUMNS} FROM conversation_turns WHERE id = %s", (turn_id,)
    )
    if row is None:
        raise HTTPException(404, "No such answer.")
    return view(row)


@app.get(
    "/api/conversations/{conversation_id}/export",
    response_class=PlainTextResponse,
)
def export(
    conversation_id: UUID,
    conn: Conn,
    format: Annotated[Literal["md", "json"], Query()] = "md",
) -> PlainTextResponse:
    """The conversation as Markdown or JSON, with each answer's sources."""
    if not conversation_exists(conn, conversation_id):
        raise HTTPException(404, "No such conversation.")
    turns = [
        {**row, "error": PUBLIC_ERROR if row["error"] else None}
        for row in stored_turns(conn, conversation_id)
    ]
    if format == "json":
        body, media = conversation.json_export(turns), "application/json"
    else:
        body, media = conversation.markdown_export(turns), "text/markdown"
    name = f"seimoteka.{format}"
    return PlainTextResponse(
        body,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@app.get("/api/meta")
def meta(conn: Conn) -> Meta:
    """The chat model, the question limit, and how much of the record is loaded."""
    row = one(
        conn,
        "SELECT (SELECT max(voted_at AT TIME ZONE 'Europe/Vilnius')::date "
        "FROM votes) AS last_vote, "
        "(SELECT count(*) FROM votes WHERE has_individual_results) AS votes, "
        "coalesce((SELECT chunks FROM corpus_stats), "
        "(SELECT count(*) FROM chunks)) AS passages",
    )
    raw_days = os.getenv("RETENTION_DAYS", "").strip()
    days = (int(raw_days) or None) if raw_days else None
    return Meta(
        model=CHAT_MODEL, max_question=bot.MAX_QUESTION, retention_days=days, **row
    )


@app.get("/api/health")
def health(conn: Conn) -> dict[str, str]:
    conn.execute("SELECT 1")
    return {"status": "ok"}


app.include_router(pages.router(connection))
app.include_router(parties.router(connection, address))
app.include_router(projects.router(connection))
app.include_router(promises.router(connection))
app.include_router(accounts.router(connection, address))
app.include_router(stats.router(connection, address))
app.include_router(interviews.router(connection))


# Last, so the routes above come first: the web app at /, from one server.
if WEB_BUILD.is_dir():
    site = StaticFiles(directory=WEB_BUILD, html=True)
    if SITE_DATA:  # files ingest.daily keeps current, before the ones in the build
        site.all_directories.insert(0, SITE_DATA)
    app.mount("/", site, name="web")
