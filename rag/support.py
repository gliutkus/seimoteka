"""A second model reads each statement of an answer beside the sources it cites.

rag.validation proves that an answer's links are real. This asks the next question,
whether what a link leads to says what the sentence says: a right link beside a
wrong number, a wrong speaker or a reversed vote passes the first check and not this
one. As for the vote explanations, the checker is another company's model than the
one that wrote the answer, and is told to judge by the sources alone.

The answer is cut into statements by code, each ending with the links that stand
after it, and each is shown to the checker with the rows the turn's tools returned
under those links. Text with no link, such as a computed figure, is judged by all of
them. What rag.agent does with the result:

- unsupported: the model rewrites the answer once, told what was wrong; an answer
  that fails again is withheld, as one with a wrong link is;
- unchecked (the checker failed, timed out or left a statement out): the answer is
  shown, and the turn says that it was not checked.

It is off unless SUPPORT_CHECK=1: how often it is right, and what it costs, is in
reports/support.md. It is a model's judgement, not proof.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field

from langchain.messages import HumanMessage, SystemMessage
from langchain_openrouter import ChatOpenRouter
from pydantic import BaseModel, Field

from ingest.config import OPENROUTER_API_KEY

from . import prompts
from .query import structured
from .validation import MARKDOWN, SOURCES

ENABLED = os.getenv("SUPPORT_CHECK", "0").strip() == "1"
SUPPORT_MODEL = os.getenv("SUPPORT_MODEL", "google/gemini-3.1-flash-lite")
TIMEOUT_MS = 20_000  # the answer waits for the check; past this it goes unchecked

LINK = re.compile(r"\[[^\]]*\]\(([^)\s]*)\)")
# One or more links with nothing but punctuation between them, and what closes them.
LINKS = re.compile(rf"{LINK.pattern}(?:[\s,;(]*{LINK.pattern})*[).,;]*")


log = logging.getLogger(__name__)


class Verdict(BaseModel):
    statement: int
    reason: str = Field(
        description="What in the statement the sources do not support, in a few "
        "words; empty if nothing."
    )
    supported: bool = Field(description="The decision that follows from the reason.")


class Verdicts(BaseModel):
    """Whether the sources support each numbered statement."""

    verdicts: list[Verdict]


@dataclass
class Statement:
    text: str
    urls: list[str]


@dataclass
class Result:
    """What the check found. `error` says why there was none, and is for the
    operator; `unsupported` holds (statement, reason)."""

    statements: int = 0
    unsupported: list[tuple[str, str]] = field(default_factory=list)
    error: str | None = None
    usage: dict | None = None

    @property
    def status(self) -> str:
        if self.unsupported:
            return "unsupported"
        return "unchecked" if self.error else "supported"


def statements(answer: str) -> list[Statement]:
    """The answer cut after every link or run of links, and at every line end."""
    found = []
    for line in answer.splitlines():
        start = 0
        for match in LINKS.finditer(line):
            urls = [MARKDOWN.normalizeLink(u) for u in LINK.findall(match.group())]
            found.append(Statement(line[start : match.end()], urls))
            start = match.end()
        found.append(Statement(line[start:], []))
    return [s for s in found if re.search(r"\w", LINK.sub("", s.text))]


def material(results: list[tuple[str, str]]) -> tuple[dict[str, list[str]], list[str]]:
    """What the tools returned: the rows under each source link, and what each
    result says beside its rows (whose votes these are, what a choice means, the
    figures computed)."""
    rows: dict[str, list[str]] = {}
    beside = []
    for tool, content in results:
        body = json.loads(content)
        lists = SOURCES.get(tool, ())
        for name, source in lists:
            for row in body.get(name) or []:
                text = json.dumps(row, ensure_ascii=False)
                if "mp" in body:
                    text = f"{body['mp']}: {text}"
                kept = rows.setdefault(MARKDOWN.normalizeLink(row[source]), [])
                if text not in kept:
                    kept.append(text)
        skipped = {name for name, _ in lists} | {"also_searched_as"}
        rest = {key: value for key, value in body.items() if key not in skipped}
        if rest:
            beside.append(f"{tool}: {json.dumps(rest, ensure_ascii=False)}")
    return rows, beside


def request(question: str, answer: str, results: list[tuple[str, str]]) -> str:
    """What the checker reads: the sources by number, then the statements, each with
    the numbers of the sources it cites."""
    rows, beside = material(results)
    number = {url: n for n, url in enumerate(rows, 1)}
    shown = [f"[S{number[url]}]\n" + "\n".join(texts) for url, texts in rows.items()]
    shown += [f"[TOOL] {text}" for text in beside]
    listed = []
    for n, statement in enumerate(statements(answer), 1):
        cited = ", ".join(f"S{number[u]}" for u in statement.urls if u in number)
        text = " ".join(LINK.sub("", statement.text).split())
        listed.append(f"{n}. (cites {cited or 'nothing'}) {text}")
    return (
        f"QUESTION\n{question}\n\nSOURCES\n" + "\n\n".join(shown) + "\n\nSTATEMENTS\n"
        "" + "\n".join(listed)
    )


def check(model, question: str, answer: str, results: list[tuple[str, str]]) -> Result:
    """The answer's statements read beside `results`, the successful tool results of
    the turn as (tool, content). It never raises: a check that could not be made is
    a Result that says so."""
    found = statements(answer)
    outcome = Result(statements=len(found))
    try:
        parsed, outcome.usage = structured(
            model,
            Verdicts,
            [
                SystemMessage(prompts.SUPPORT),
                HumanMessage(request(question, answer, results)),
            ],
        )
    except Exception as exc:  # the provider, the network, a timeout
        outcome.error = f"{type(exc).__name__}: {exc}"
        log.warning("support check failed: %s", outcome.error)
        return outcome
    if parsed is None:
        outcome.error = "the checker's reply did not parse"
        return outcome
    verdicts = {v.statement: v for v in parsed.verdicts}
    for n, statement in enumerate(found, 1):
        verdict = verdicts.get(n)
        if verdict is None:
            outcome.error = f"no verdict on statement {n} of {len(found)}"
        elif not verdict.supported and not verdict.reason.strip():
            # it contradicts itself: nothing is wrong, yet not supported
            outcome.error = f"statement {n} was rejected without a reason"
        elif not verdict.supported:
            outcome.unsupported.append((statement.text.strip(), verdict.reason))
    if outcome.error:
        log.warning("support check incomplete: %s", outcome.error)
    return outcome


def build_checker(model: str = SUPPORT_MODEL) -> ChatOpenRouter:
    return ChatOpenRouter(
        model=model,
        api_key=OPENROUTER_API_KEY,
        # Claude Sonnet 5 models refuse the parameter.
        temperature=None if model.startswith("anthropic/claude-sonnet-5") else 0,
        max_tokens=2000,
        max_retries=0,
        request_timeout=TIMEOUT_MS,
        app_title="Seimoteka",
    )


def checker() -> ChatOpenRouter | None:
    """The checking model, or None while the check is off."""
    return build_checker() if ENABLED else None
