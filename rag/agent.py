"""The chatbot: a LangChain agent over the tools in rag.toolkit.

    uv run python -m rag.agent "Kaip balsavo Rima Baškienė dėl PVM lengvatų?"

The model never touches the database: it calls the tools (rag.toolkit), and its
answer is shown only if every link in it is a source a tool returned
(rag.validation). What the model is told is in rag.prompts; what a turn keeps of
earlier turns, in rag.memory; the query log, in rag.turnlog.

`turn` is a whole turn with query translation (rag.query): screened without the
model, then routed and split into parts, then answered by an agent offered the
routed tools, whose every document search is rewritten into the record's words.
`run` streams one turn of an agent already built.

The model is CHAT_MODEL on OpenRouter, with OPENROUTER_API_KEY from .env. Put a
credit limit on the key before running this.
"""

from __future__ import annotations

import argparse
import contextvars
import re
import threading
from collections.abc import Iterator
from datetime import date, datetime

import psycopg
from langchain.agents import create_agent
from langchain.agents.middleware import (
    ModelCallLimitMiddleware,
    ModelFallbackMiddleware,
    ModelResponse,
    ToolCallLimitMiddleware,
    ToolErrorMiddleware,
    wrap_model_call,
)
from langchain.messages import AIMessage, HumanMessage, ToolMessage
from langchain_openrouter import ChatOpenRouter

from ingest.config import (
    CHAT_FALLBACK_MODEL,
    CHAT_MODEL,
    DATABASE_URL,
    OPENROUTER_API_KEY,
)

from . import guard, injection, memory, prompts, support
from . import query as translation
from .people import find_mps
from .toolkit import (
    VOTE_SOURCE,
    ambiguous,
    as_json,
    correctable,
    fraction_names,
    make_tools,
)
from .tools import VILNIUS
from .validation import Evidence

MAX_QUESTION = 1000
UNGROUNDED = (
    "Nepavyko gauti duomenų iš Seimo įrašo, todėl į šį klausimą neatsakau. "
    "I could not retrieve this from the record, so I am not answering it."
)
INVALID_ANSWER = (
    "Atsakymo nepavyko susieti su rastais šaltiniais, todėl jo nerodau. Pabandykite "
    "performuluoti klausimą. The answer could not be matched to the sources found, "
    "so I am not showing it. Try rephrasing the question."
)
OVER_BUDGET = (
    "Šis klausimas pareikalavo daugiau paieškų, nei leidžiama vienam atsakymui, "
    "todėl atsakymo nerodau. Rasti duomenys pateikti lentelėse; pabandykite "
    "užduoti siauresnį klausimą. The question needed more searches than one "
    "answer is allowed, so I am not showing an answer. What was found is in the "
    "tables; try a narrower question."
)
MODEL_TIMEOUT_MS = 60_000  # a stalled provider fails the call, not the page
# Calls one pass of the agent may make. Logged turns have used one or two tool
# calls, and a question split into parts a few more; the limits stop a model
# that keeps searching, not a question that needs several searches.
MAX_MODEL_CALLS = 10
MAX_TOOL_CALLS = 8
# The tools a route offers (rag.query); any other route offers every tool. A
# question about programmes alone is not offered programme_votes: given it, the
# model answered a programme question with votes nobody asked about.
VOTE_TOOLS = frozenset(
    {
        "voting_record",
        "find_votes",
        "voting_agreement",
        "fraction_cohesion",
        "programme_votes",
    }
)
DOCUMENT_TOOLS = frozenset({"search_documents"})
ROUTED = {"votes": VOTE_TOOLS, "documents": DOCUMENT_TOOLS}
# programme_votes returns programme passages with the votes, so for a question
# that needs both kinds it counts as each.
BOTH_KINDS = (VOTE_TOOLS, DOCUMENT_TOOLS | {"programme_votes"})

# --------------------------------------------------------------------- agent


def system_prompt(conn, today: date) -> str:
    fractions = "\n".join(
        f"  - {abbrev}: {name}" for abbrev, name in fraction_names(conn)
    )
    return prompts.system(today.isoformat(), fractions)


_MODELS: dict[tuple, ChatOpenRouter] = {}
_MODELS_LOCK = threading.Lock()
TURN_USAGE: contextvars.ContextVar[dict | None] = contextvars.ContextVar(
    "turn_usage", default=None
)
_IN_RECITE: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "in_recite", default=False
)
_CURRENT_QUESTION: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "current_question", default=None
)


def build_model(model: str = CHAT_MODEL) -> ChatOpenRouter:
    if not OPENROUTER_API_KEY:
        raise RuntimeError("OPENROUTER_API_KEY is not set in .env")
    cache_key = (ChatOpenRouter, model, OPENROUTER_API_KEY)
    with _MODELS_LOCK:
        cached = _MODELS.get(cache_key)
        if cached is None:
            cached = ChatOpenRouter(
                model=model,
                api_key=OPENROUTER_API_KEY,
                temperature=0,
                max_tokens=2000,
                max_retries=1,
                request_timeout=MODEL_TIMEOUT_MS,
                app_title="Seimoteka",
            )
            _MODELS[cache_key] = cached
        return cached


def fallback_model() -> ChatOpenRouter | None:
    """The model that answers when the chat model's calls fail, if one is set."""
    if not CHAT_FALLBACK_MODEL or CHAT_FALLBACK_MODEL == CHAT_MODEL:
        return None
    return build_model(CHAT_FALLBACK_MODEL)


SEARCHED_FOR_MODEL = "searched_for_model"  # response_metadata flag


def question_text(content: str) -> str:
    """The user's question in the message the model reads, without the numbered
    parts or the note on what earlier turns resolved that `run` adds after it."""
    for mark in (f"\n\n{prompts.PARTS_MARK}\n", f"\n\n{memory.MARK}"):
        content = content.split(mark, 1)[0]
    return content.strip()


def search_instead(request, response, question: str):
    """`response` if the model called a tool. If it answered without one, although
    asked to call one (gemini-2.5-flash through OpenRouter can ignore
    tool_choice="required"), and document search is offered, the model's reply is
    dropped and document search runs with the user's question, as a tool call made
    by code: the model then answers from what the record holds, or says it does
    not show it. The dropped reply's tokens and cost stay counted on the call."""
    reply = next((m for m in response.result if isinstance(m, AIMessage)), None)
    offered = {getattr(t, "name", None) for t in request.tools}
    query = question_text(question)[:300].strip()
    if (
        reply is None
        or reply.tool_calls
        or "search_documents" not in offered
        or len(query) < 2
    ):
        return response
    call = {
        "name": "search_documents",
        "args": {"query": query},
        "id": "searched-for-model",
        "type": "tool_call",
    }
    searched = AIMessage(
        content="",
        tool_calls=[call],
        usage_metadata=reply.usage_metadata,
        response_metadata={**reply.response_metadata, SEARCHED_FOR_MODEL: True},
    )
    return ModelResponse(result=[searched])


def consult(required: tuple[frozenset[str], ...] = ()):
    """Middleware. Until a tool has run in this turn the model must call one:
    nothing about the record, not even the names to ask the user about, is written
    from memory. If the model answers without one anyway, document search runs in
    its place where it is offered (`search_instead`). Given `required` kinds of
    tool, until one of each kind has run the model is offered only the tools of
    the first kind still missing. A rewrite of an answer
    (_IN_RECITE) is not a question: the model rewrites from the tool results
    it has and calls no tool, so the rewrite cannot bring in sources the checked
    answer did not have."""

    @wrap_model_call
    def look_first(request, handler):
        if _IN_RECITE.get():
            response = handler(request.override(tool_choice="none"))
            # Providers may ignore tool_choice="none"; strip any rogue tool calls
            # so a recite pass can never execute tools or add new sources.
            cleaned = [
                AIMessage(
                    content=m.content,
                    usage_metadata=m.usage_metadata,
                    response_metadata=m.response_metadata,
                )
                if isinstance(m, AIMessage) and m.tool_calls
                else m
                for m in response.result
            ]
            return ModelResponse(result=cleaned)
        messages = list(request.messages)
        question = max(
            (i for i, m in enumerate(messages) if isinstance(m, HumanMessage)),
            default=-1,
        )
        tool_msgs = [m for m in messages[question + 1 :] if isinstance(m, ToolMessage)]
        ran = {m.name for m in tool_msgs}
        succeeded = {m.name for m in tool_msgs if m.status != "error"}
        raw_question = _CURRENT_QUESTION.get()
        if raw_question is None:
            content = messages[question].content if question >= 0 else ""
            raw_question = content if isinstance(content, str) else ""
        if not ran:
            response = handler(request.override(tool_choice="any"))
            if not raw_question:
                return response
            return search_instead(request, response, raw_question)
        missing = next((kind for kind in required if not succeeded & kind), None)
        offered = [
            t for t in request.tools if getattr(t, "name", None) in (missing or ())
        ]
        if offered:
            sub_request = request.override(tools=offered, tool_choice="any")
            response = handler(sub_request)
            if raw_question:
                return search_instead(sub_request, response, raw_question)
            return response
        return handler(request)

    return look_first


def today_in_vilnius() -> date:
    """The day where the Seimas sits; the server's clock is often on UTC."""
    return datetime.now(VILNIUS).date()


def build_agent(
    conn,
    model=None,
    *,
    today: date | None = None,
    plan: translation.Plan | None = None,
    rewriter=None,
    fallback=None,
):
    """The agent for a turn. Under a plan it is offered the routed tools, and a
    question that needs both kinds must consult a tool of each before answering. A
    model call that fails is made again with `fallback`, when one is given."""
    route = plan.route if plan is not None else None
    offered = [
        t
        for t in make_tools(conn, rewriter, fallback=fallback)
        if route not in ROUTED or t.name in ROUTED[route]
    ]
    required = BOTH_KINDS if route == "both" else ()
    return create_agent(
        model=model if model is not None else build_model(),
        tools=offered,
        system_prompt=system_prompt(conn, today or today_in_vilnius()),
        middleware=[
            consult(required),
            # past the limit the run ends with a message of its own (OVER_BUDGET)
            ModelCallLimitMiddleware(run_limit=MAX_MODEL_CALLS, exit_behavior="end"),
            # past this limit a tool call returns an error and the model answers
            # from what it has
            ToolCallLimitMiddleware(run_limit=MAX_TOOL_CALLS),
            ToolErrorMiddleware(on_error=correctable),
            # innermost, so the fallback gets the tools and tool_choice consult set
            *([ModelFallbackMiddleware(fallback)] if fallback is not None else []),
        ],
    )


BARE_LINK = re.compile(r"(?<!\])\[(https?://[^\]\s]+)\](?!\()")
COPIED_NOTE = re.compile(r"\s*\[" + re.escape(VOTE_SOURCE) + r"\]")
# Where a preview or truncated answer may end. Skips common Lithuanian
# abbreviations (m., d., Nr., str., t., p., pvz.) and single-letter initials.
SENTENCE_END = re.compile(r"[.!?]\s|\n")
ABBREV_BEFORE_DOT = re.compile(
    r"(?:^|[\s(\[„])(?:[A-ZĄČĘĖĮŠŲŪŽ]|m|d|Nr|nr|str|t|p|pvz|kt|pan|prof|dr)\.$"
)
WHOLE_LINK = re.compile(r"\]\([^)\s]*\)")
TRUNCATED = ("length", "max_tokens", "MAX_TOKENS")


def _safe_cut(text: str) -> str:
    """Cut a truncated answer at the latest complete sentence or Markdown link,
    avoiding Lithuanian abbreviations and unclosed Markdown links."""
    ends = []
    for m in SENTENCE_END.finditer(text):
        pos = m.end()
        prefix = text[:pos].rstrip()
        if prefix.endswith(".") and ABBREV_BEFORE_DOT.search(prefix):
            continue
        if prefix.count("[") != prefix.count("]"):
            continue
        ends.append(pos)
    for m in WHOLE_LINK.finditer(text):
        pos = m.end()
        if text[:pos].count("[") == text[:pos].count("]"):
            ends.append(pos)
    return text[: max(ends)].rstrip() if ends else text


def linkify(answer: str) -> str:
    """Citations written as [https://...] become [šaltinis](https://...), so they
    render as links, and a VOTE_SOURCE note copied into the answer in brackets is
    dropped; everything else is left as the model wrote it."""
    return BARE_LINK.sub(r"[šaltinis](\1)", COPIED_NOTE.sub("", answer))


def clean_question(text: str) -> str:
    """The question without control or invisible characters, and with a no-break
    or any other space as a plain one; empty and overlong ones refused. Dropped,
    the no-break space of a name pasted from a web page would join two words;
    kept, an invisible character splits one, for the screens and the name lookup."""
    text = "".join(
        ch if ch in "\n\t" or not ch.isspace() else " "
        for ch in guard.visible(text)
        if ch.isprintable() or ch.isspace()
    ).strip()
    if not text:
        raise ValueError("The question is empty.")
    if len(text) > MAX_QUESTION:
        raise ValueError(f"Questions are limited to {MAX_QUESTION} characters.")
    return text


def ambiguous_names(
    conn, question: str, resolved_mps: list[str] | None = None
) -> list[str]:
    """The MPs a surname in the question could mean, when it fits more than one and
    no given name (or earlier resolved turn) decides; otherwise an empty list."""
    known = set(resolved_mps or ())
    by_surname: dict[str, list[str]] = {}
    for candidate in find_mps(conn, question):
        if not candidate.given_name_matched:
            surname = candidate.full_name.split()[-1]
            by_surname.setdefault(surname, []).append(candidate.full_name)
    for group in by_surname.values():
        if len(group) > 1 and len(known & set(group)) != 1:
            return sorted(group)
    return []


def clarification(names: list[str]) -> str:
    return (
        f"Klausime minima pavardė tinka keliems Seimo nariams: {', '.join(names)}. "
        "Kurį turite omenyje?"
    )


def new_usage() -> dict:
    return {"model_calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}


def add_usage(total: dict, more: dict | None, *, track_live: bool = False) -> dict:
    """`total` with a model call's usage added to it; a count missing is zero."""
    for key in total:
        total[key] += (more or {}).get(key, 0)
    if track_live and more:
        live = TURN_USAGE.get()
        if live is not None and live is not total:
            for key in live:
                live[key] += more.get(key, 0)
    return total


def screen(
    conn,
    question: str,
    history: list[dict] | None = None,
    resolved: dict[str, list[str]] | None = None,
) -> list[dict]:
    """The events of a turn answered without the model: a refusal by the guard or the
    injection classifier, or a request to say which of several MPs a surname means
    (given `conn`). Empty when the question goes on to the model."""
    refusal = guard.conversation(question, history or [])
    if refusal:
        return [
            {"type": "guard", "reason": refusal.reason},
            {"type": "answer", "text": refusal.text, "usage": new_usage()},
        ]
    if injection.attempt(question):
        return [
            {"type": "guard", "reason": "injection"},
            {"type": "answer", "text": guard.INJECTION, "usage": new_usage()},
        ]
    # Asked by the model, the question named people from memory; asked here, the
    # names come from the roster.
    names = (
        ambiguous_names(conn, question, (resolved or {}).get("mps"))
        if conn is not None
        else []
    )
    if names:
        return [
            {"type": "clarify", "names": names},
            {"type": "answer", "text": clarification(names), "usage": new_usage()},
        ]
    return []


def run(
    agent,
    history: list[dict],
    question: str,
    conn=None,
    parts: list[str] | None = None,
    *,
    stream_answers: bool = False,
    earlier: str = "",
    _prescreened: bool = False,
    checker=None,
) -> Iterator[dict]:
    """One turn, streamed as events as the agent works.

    `history` holds earlier turns as {"role", "content"} dicts, of which the model
    reads the most recent (rag.memory.trimmed); `parts` the question's parts from
    a plan, and `earlier` what earlier turns resolved (rag.memory.note), both
    shown to the model after the question. Events
    have a "type": "tool_call" (name, args), "tool_result" or "tool_error" (name,
    content, artifact), "guard" (reason) when a screen refuses the question
    without calling the model, "clarify" (names) when a surname fits several MPs
    and the user is asked which one, in words taken from the roster rather than
    the model's, "searched_for_model" just before a document search that code
    ran because the model answered without calling a tool, "recite" (reason)
    when the answer cited nothing or left a URL
    bare and the model is asked once to rewrite it with its sources linked,
    "support" (status, statements, unsupported) when `checker`, a chat model, has
    read the answer beside its sources (rag.support): "supported"; "unsupported",
    after which the model rewrites the answer once, and an answer that fails again
    is withheld; or "unchecked", when the check failed and the answer is shown
    without it,
    "truncated" when the answer hit the output limit, "over_budget" when the
    agent made as many model calls as a turn may (MAX_MODEL_CALLS), "ungrounded"
    (errors) when no tool returned anything to answer from, "validation_error"
    (reason) when the answer links something no tool returned or cites nothing
    (rag.validation), and finally "answer" (text, and the token usage and cost
    summed over the turn's model calls, the query rewriting included). After
    "over_budget", "ungrounded" or "validation_error" the model's answer is
    withheld.

    With `stream_answers`, "preview" events carry the answer while the model
    writes it: the text up to its latest sentence end, whenever that passes the
    same checks, or an empty text when the model turns to a tool call instead.
    The "answer" event replaces the preview. With a `checker` there are none: no
    text is sent before it has been checked.
    """
    if not _prescreened:
        question = clean_question(question)
        screened = screen(conn, question, history)
        if screened:
            yield from screened
            return
    safe_question = question.replace(prompts.PARTS_MARK, "—").replace(
        memory.MARK, "Earlier note"
    )
    content = safe_question
    if parts and len(parts) > 1:
        numbered = "\n".join(f"{n}. {part}" for n, part in enumerate(parts, 1))
        content = f"{safe_question}\n\n{prompts.PARTS_MARK}\n{numbered}"
    if earlier:
        content = f"{content}\n\n{earlier}"
    messages = [*memory.trimmed(history), {"role": "user", "content": content}]
    usage, answer, errors, names = new_usage(), "", [], []
    evidence = Evidence()
    finish = None  # why the model stopped writing its answer
    over_budget = False  # the agent made as many model calls as a pass may
    written, checked = "", 0  # the answer as streamed so far, and how far checked
    streamed = stream_answers and checker is None
    modes = ["updates", "messages"] if streamed else ["updates"]
    conversation = messages
    results = []  # the successful tool results, for the checker
    rewritten = set()  # what the model has been asked to rewrite the answer for
    while True:
        said = []  # the model's and the tools' messages in this pass
        stream = iter(agent.stream({"messages": conversation}, stream_mode=modes))
        while True:
            q_tok = _CURRENT_QUESTION.set(question)
            r_tok = _IN_RECITE.set(bool(rewritten))
            try:
                mode, chunk = next(stream)
            except StopIteration:
                break
            finally:
                _IN_RECITE.reset(r_tok)
                _CURRENT_QUESTION.reset(q_tok)
            if mode == "messages":
                message, metadata = chunk
                if metadata.get("langgraph_node") != "model":
                    continue  # a tool's own model call, such as query rewriting
                if message.tool_calls or getattr(message, "tool_call_chunks", None):
                    if written:
                        yield {"type": "preview", "text": ""}
                    written, checked = "", 0
                    continue
                written += message.text
                ends = [m.end() for m in SENTENCE_END.finditer(written, checked)]
                if ends:
                    checked = ends[-1]
                    preview = linkify(written[:checked])
                    if evidence.check(preview) is None:
                        yield {"type": "preview", "text": preview}
                continue
            for node, update in chunk.items():
                if not isinstance(update, dict):
                    continue
                if node.startswith(ModelCallLimitMiddleware.__name__):
                    # it adds a message only when it ends the run, and that
                    # message is not the model's answer
                    over_budget |= bool(update.get("messages"))
                    continue
                for message in update.get("messages", []):
                    if isinstance(message, AIMessage | ToolMessage):
                        said.append(message)
                    if isinstance(message, AIMessage):
                        add_usage(
                            usage,
                            translation.usage_of(message),
                            track_live=True,
                        )
                        if message.tool_calls and written:
                            # streamed text the middleware replaced with a call
                            yield {"type": "preview", "text": ""}
                            written, checked = "", 0
                        if message.response_metadata.get(SEARCHED_FOR_MODEL):
                            yield {"type": SEARCHED_FOR_MODEL}
                        for call in message.tool_calls:
                            yield {
                                "type": "tool_call",
                                "name": call["name"],
                                "args": call["args"],
                            }
                        if not message.tool_calls:
                            answer = message.text
                            finish = message.response_metadata.get("finish_reason")
                    elif isinstance(message, ToolMessage):
                        if message.status == "error":
                            errors.append(str(message.content))
                            names = ambiguous(message.content) or names
                        else:
                            evidence.add(message.name, message.content)
                            results.append((message.name, message.content))
                        if isinstance(message.artifact, dict):
                            add_usage(
                                usage,
                                message.artifact.get("usage"),
                                track_live=True,
                            )
                        yield {
                            "type": "tool_error"
                            if message.status == "error"
                            else "tool_result",
                            "name": message.name,
                            "content": message.content,
                            "artifact": message.artifact,
                        }
        truncated = bool(answer) and finish in TRUNCATED
        if truncated:
            yield {"type": "truncated"}
            answer = _safe_cut(answer)
        answer = linkify(answer)
        reason = evidence.check(answer)
        if over_budget:
            break
        request = prompts.RECITE.get(reason)
        if reason is None and checker is not None:
            result = support.check(checker, question, answer, results)
            add_usage(usage, result.usage, track_live=True)
            yield {
                "type": "support",
                "status": result.status,
                "statements": result.statements,
                "unsupported": len(result.unsupported),
            }
            if result.unsupported:
                reason = "unsupported"
                request = prompts.unsupported(result.unsupported)
        # The model rewrites an answer once for its citations and once for its
        # claims, with the tool results still in view and no tool offered (consult);
        # the rewrite is checked like any answer.
        if request is None or reason in rewritten or truncated:
            break
        rewritten |= {"unsupported"} if reason == "unsupported" else set(prompts.RECITE)
        if reason != "unsupported":
            yield {"type": "recite", "reason": reason}
        if written:
            yield {"type": "preview", "text": ""}
        written, checked = "", 0
        conversation = [*conversation, *said, HumanMessage(request)]
    if over_budget:
        yield {"type": "over_budget"}
        answer = OVER_BUDGET
    elif names and not evidence.usable:
        # A name fitted several MPs and nothing else was found: ask which one,
        # naming them as the roster does rather than as the model wrote them.
        yield {"type": "clarify", "names": names}
        answer = clarification(names)
    elif reason == "no_evidence":
        # Nothing supports what the model wrote: every call failed or found nothing.
        yield {"type": "ungrounded", "errors": errors}
        answer = UNGROUNDED
    elif reason:
        yield {"type": "validation_error", "reason": reason}
        answer = INVALID_ANSWER
    yield {"type": "answer", "text": answer, "usage": usage}


def turn(
    conn,
    history: list[dict],
    question: str,
    *,
    model=None,
    planner=None,
    rewriter=None,
    fallback=None,
    today: date | None = None,
    stream_answers: bool = False,
    resolved: dict[str, list[str]] | None = None,
    checker=None,
) -> Iterator[dict]:
    """One turn with query translation, streamed as `run` streams it, with a "plan"
    event (route, parts) before the agent runs. `resolved` is what earlier turns'
    tools resolved (rag.memory.resolved), shown to the planner and the model. The
    planner and the rewriter default to the chat model. A plan that fails leaves
    the route unsure and says so in a "plan_error" event; the question is still
    answered. `checker` reads the answer beside its sources (`run`)."""
    question = clean_question(question)
    screened = screen(conn, question, history, resolved=resolved)
    if screened:
        yield from screened
        return
    model = model if model is not None else build_model()
    planner = planner if planner is not None else model
    rewriter = rewriter if rewriter is not None else planner
    earlier = memory.note(resolved or {})
    try:
        plan, plan_usage = translation.plan(planner, question, history, earlier)
    except Exception as exc:  # the provider or the reply; try fallback, then go on
        if fallback is not None and fallback is not planner:
            try:
                plan, plan_usage = translation.plan(
                    fallback, question, history, earlier
                )
            except Exception as fb_exc:
                plan = translation.Plan(route="unsure", parts=[question])
                plan_usage = new_usage()
                yield {
                    "type": "plan_error",
                    "error": f"{type(fb_exc).__name__}: {fb_exc}",
                }
        else:
            plan = translation.Plan(route="unsure", parts=[question])
            plan_usage = new_usage()
            yield {"type": "plan_error", "error": f"{type(exc).__name__}: {exc}"}
    add_usage(new_usage(), plan_usage, track_live=True)
    yield {"type": "plan", "route": plan.route, "parts": plan.parts}
    agent = build_agent(
        conn, model, today=today, plan=plan, rewriter=rewriter, fallback=fallback
    )
    for event in run(
        agent,
        history,
        question,
        conn,
        parts=plan.parts,
        stream_answers=stream_answers,
        earlier=earlier,
        _prescreened=True,
        checker=checker,
    ):
        if event["type"] == "answer":
            add_usage(event["usage"], plan_usage)
        yield event


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("question")
    ap.add_argument("--model", default=CHAT_MODEL)
    args = ap.parse_args(argv)
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        for event in turn(
            conn,
            [],
            args.question,
            model=build_model(args.model),
            checker=support.checker(),
        ):
            if event["type"] == "plan":
                print(f"◇ {event['route']}: {as_json(event['parts'])}")
            elif event["type"] == "tool_call":
                print(f"→ {event['name']} {as_json(event['args'])}")
            elif event["type"] in ("tool_result", "tool_error"):
                print(
                    f"← {event['name']} {event['type']}: {str(event['content'])[:200]}"
                )
            elif event["type"] == "answer":
                print(f"\n{event['text']}\n\n{as_json(event['usage'])}")


if __name__ == "__main__":
    main()
