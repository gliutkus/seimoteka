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

import os
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from queue import SimpleQueue
from typing import Annotated, Literal
from uuid import UUID, uuid4

import psycopg
from fastapi import Cookie, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse
from fastapi.sse import EventSourceResponse
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from ingest.config import CHAT_MODEL, DATABASE_URL
from rag import agent as bot
from rag import conversation, embed, support, turnlog

from . import accounts, limits, pages, stats
from .events import EVENT, Event, Failed, Source, Sources, TurnStarted, Usage

# The built web app (`npm run build` in web/), served at / when it is there.
WEB_BUILD = Path(__file__).resolve().parent.parent / "web" / "dist"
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


def _db_pool() -> ConnectionPool:
    global _POOL
    with _POOL_LOCK:
        if _POOL is None:
            _POOL = ConnectionPool(
                DATABASE_URL,
                min_size=2,
                max_size=16,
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
    if "pytest" not in sys.modules and embed.local_available():
        threading.Thread(target=embed.warmup_local, daemon=True).start()
    try:
        yield
    finally:
        # Turns whose browser left are still to be saved, which needs the pool.
        deadline = time.monotonic() + SHUTDOWN_SECONDS
        for thread in list(_ANSWERING):
            thread.join(max(0.0, deadline - time.monotonic()))
        _close_pool()


app = FastAPI(
    title="Seimoteka",
    summary="Questions about the Lithuanian Seimas, answered from its record.",
    lifespan=lifespan,
)


# ------------------------------------------------------------------ dependencies


def connections() -> Connect:
    """Where connections come from: each `with` block gets one of its own. Rows are
    tuples, as rag expects; the API's own queries ask for dicts (`dicts`)."""
    return _db_pool().connection


def connection(
    connect: Annotated[Connect, Depends(connections)],
) -> Iterator[psycopg.Connection]:
    """One pooled connection per request."""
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
    uvicorn's --proxy-headers sets it from X-Forwarded-For."""
    return request.client.host if request.client else "unknown"


def admin(
    conn: Conn,
    session: Annotated[
        str | None, Cookie(alias=accounts.SESSION, include_in_schema=False)
    ] = None,
) -> bool:
    """Whether the operator is asking: the limits below do not apply to them. The
    OpenRouter key's own credit limit still does."""
    return accounts.is_admin(conn, session)


Admin = Annotated[bool, Depends(admin)]


@app.post("/api/conversations", status_code=201)
def new_conversation(conn: Conn, request: Request, admin: Admin) -> ConversationView:
    if not admin:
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


def asked(
    conversation_id: UUID, ask: Ask, conn: Conn, request: Request, admin: Admin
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
    turns = one(
        conn,
        "SELECT count(*) AS n FROM conversation_turns WHERE conversation_id = %s",
        (conversation_id,),
    )
    limits.per_conversation(turns["n"])
    limits.daily_cost(conn)
    limits.per_address(limits.questions, address(request))
    return question


def start_turn(
    conversation_id: UUID,
    question: Annotated[str, Depends(asked)],
    conn: Conn,
    connect: Annotated[Connect, Depends(connections)],
    run: Annotated[Runner, Depends(runner)],
    request: Request,
    response: Response,
    session: Annotated[
        str | None, Cookie(alias=accounts.SESSION, include_in_schema=False)
    ] = None,
    visitor: Annotated[
        str | None, Cookie(alias=accounts.VISITOR, include_in_schema=False)
    ] = None,
) -> SimpleQueue:
    """Start answering, and return the queue its events arrive on, None last. The
    conversation is claimed until the turn has ended, whoever is still reading.
    Someone not signed in uses up a free question (api/accounts.py), or gets a 401;
    that is the last check, so a question refused for another reason uses up none."""
    events: SimpleQueue = SimpleQueue()
    free = None  # the visitor's token, when the question used up a free one
    thread = None
    limits.claim(conversation_id)
    try:
        if accounts.limited() and not accounts.signed_in(conn, session):
            free = accounts.take_free_question(
                conn, response, visitor, address(request)
            )
        thread = threading.Thread(
            target=answer_turn,
            args=(connect, run, conversation_id, question, free, events),
            daemon=True,
        )
        _ANSWERING.add(thread)
        thread.start()
    except BaseException:
        _ANSWERING.discard(thread)
        limits.release(conversation_id)
        accounts.give_back(conn, free)
        raise
    return events


def answer_turn(
    connect: Connect,
    run: Runner,
    conversation_id: UUID,
    question: str,
    free: str | None,
    events: SimpleQueue,
) -> None:
    """A turn's thread: answers, saves, and only then lets the conversation go and
    sends the last event, so whoever reads that event can ask again at once."""
    last: Event = Failed(message=PUBLIC_ERROR)
    try:
        with connect() as conn:
            last = finish_turn(conn, run, conversation_id, question, free, events)
    except Exception:  # no connection, or the turn could not be saved
        traceback.print_exc()
        try:
            with connect() as conn:
                accounts.give_back(conn, free)
        except Exception:
            traceback.print_exc()
    finally:
        limits.release(conversation_id)
        events.put(last)
        events.put(None)
        _ANSWERING.discard(threading.current_thread())


def finish_turn(
    conn, run: Runner, conversation_id: UUID, question: str, free, events: SimpleQueue
) -> Event:
    """Answer the question, sending each event, save the turn and return the event
    that ends it."""
    turn = {"question": question, "answer": "", "events": [], "usage": {}}
    turn["error"] = None
    turn_id = uuid4()
    started = time.monotonic()
    events.put(TurnStarted(id=turn_id))
    try:
        earlier = stored_turns(conn, conversation_id)
        for raw in run(
            conn,
            conversation.history(earlier),
            question,
            conversation.resolved(earlier),
        ):
            event = EVENT.validate_python(raw)
            if raw["type"] == "answer":
                turn["answer"], turn["usage"] = raw["text"], raw["usage"]
            elif raw["type"] not in NOT_KEPT:
                turn["events"].append(event.model_dump(mode="json"))
            events.put(event)
    except Exception as exc:  # the model provider, the network, the database
        turn["answer"] = ""
        turn["error"] = f"{type(exc).__name__}: {exc}"
    ms = round((time.monotonic() - started) * 1000)
    save_turn(conn, conversation_id, turn_id, turn, ms)
    if turn["error"]:
        accounts.give_back(conn, free)
        return Failed(message=PUBLIC_ERROR)
    try:
        turnlog.log_turn(conn, question, turn["events"], turn["usage"], ms)
    except Exception:  # the turn is saved; the log is for the operator
        traceback.print_exc()
    return Sources(items=found(turn["events"]))


@app.post(
    "/api/conversations/{conversation_id}/turns",
    response_class=EventSourceResponse,
)
def ask_question(
    events: Annotated[SimpleQueue, Depends(start_turn)],
) -> Iterator[Event]:
    """Answer a question in a conversation, as server-sent events: "turn" first,
    then the agent's events as they happen, then "answer" and "sources" (or
    "error"). The turn is saved before the last event, and also when nobody reads
    the stream to its end."""
    while (event := events.get()) is not None:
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
        "SELECT (SELECT max(voted_at)::date FROM votes) AS last_vote, "
        "(SELECT count(*) FROM votes WHERE has_individual_results) AS votes, "
        "coalesce((SELECT chunks FROM corpus_stats), "
        "(SELECT count(*) FROM chunks)) AS passages",
    )
    days = int(os.getenv("RETENTION_DAYS", "0")) or None
    return Meta(
        model=CHAT_MODEL, max_question=bot.MAX_QUESTION, retention_days=days, **row
    )


@app.get("/api/health")
def health(conn: Conn) -> dict[str, str]:
    conn.execute("SELECT 1")
    return {"status": "ok"}


app.include_router(pages.router(connection))
app.include_router(accounts.router(connection, address))
app.include_router(stats.router(connection, address))


# Last, so the routes above come first: the web app at /, from one server.
if WEB_BUILD.is_dir():
    app.mount("/", StaticFiles(directory=WEB_BUILD, html=True), name="web")
