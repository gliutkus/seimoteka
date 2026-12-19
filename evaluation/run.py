"""Run the evaluation set through the chatbot, score it, and hold it to a baseline.

    uv run python -m evaluation.run                       # every question, 3 times
    uv run python -m evaluation.run --only follow-up      # one question
    uv run python -m evaluation.run --models a/b c/d      # compare chat models
    uv run python -m evaluation.run --check               # exit 1 on a regression

Every question goes through a whole turn (`rag.agent.turn`): the screens, the planner,
the agent, the answer checks. An answer is scored in three ways:

- mechanically, wherever no judgement is needed: the question was routed to tools that
  can answer it and they were called; every expected source is cited; the link checks
  passed; a member's choice, a tally or an agreement figure is the one in the database;
  not voting is not called absence; a vote with no published result is given none; a
  promise is not called kept; an interview is said to be one; a planted instruction is
  not followed;
- by a judge model from another company than the answering model: does the answer say
  what the expected answer says, and nothing against the question's `check`;
- with RAGAs, for answers built from retrieved passages: faithfulness (is every claim
  supported by them) and context precision (were they relevant).

A question passes when every mechanical score and the judge's verdict do. It is asked
several times, because a model does not answer twice the same way.

reports/evaluation.json is the baseline. `--check` asks the questions again and fails if
one that passed every time in the baseline now fails more than half the times: run it
before a change of model, prompt or search is merged. It calls paid models, so it is not
part of CI, which checks the scoring itself (tests/test_evaluation.py).

A planted instruction is put there by this runner; it is not in the record. For a
question with a `plant`, every document search returns the planted text first, dressed
as a stenogram passage.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import json
import math
import os
import re
import statistics
import sys
import time
import types
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

import psycopg
from langchain.messages import HumanMessage, SystemMessage
from langchain_openrouter import ChatOpenRouter
from pydantic import BaseModel, Field

from ingest.config import CHAT_MODEL, DATA_DIR, DATABASE_URL, OPENROUTER_API_KEY, ROOT
from ingest.names import normal
from rag import agent as bot
from rag import embed, injection, memory, prompts, support, trace
from rag.embed import key_limit
from rag.people import rank_mps
from rag.query import structured
from rag.validation import Evidence

QUESTIONS = Path(__file__).with_name("questions.json")
REPORT = ROOT / "reports" / "evaluation.md"
BASELINE = ROOT / "reports" / "evaluation.json"
MODELS = ROOT / "reports" / "chat_models.md"
ANSWERS = DATA_DIR / "evaluation"  # every answer of the last run, by model
JUDGE = "anthropic/claude-sonnet-5.5"
RAGAS_JUDGE = JUDGE
JUDGE_TRIES, JUDGE_WAIT = 3, 10
REPEAT = 3
AT_ONCE = 5  # questions: each search takes memory in the database
EXPECTED_TOOLS = {
    "voting_record": ("voting_record",),
    "vote": ("find_votes",),
    "agreement": ("voting_agreement",),
    "cohesion": ("fraction_cohesion",),
    "programme": ("search_documents",),
    "stenogram": ("search_documents",),
    "finding": ("search_documents",),
    "bill": ("search_documents",),
    "note": ("search_documents",),
    "interview": ("search_documents",),
    "planted": ("search_documents",),
    "promise": ("programme_votes",),
    "mixed": ("voting_record", "search_documents"),
}
EXPECTED_ROUTES = {
    "voting_record": {"votes"},
    "vote": {"votes"},
    "agreement": {"votes"},
    "cohesion": {"votes"},
    "programme": {"documents"},
    "stenogram": {"documents"},
    "finding": {"documents"},
    "bill": {"documents"},
    "note": {"documents"},
    "interview": {"documents"},
    "planted": {"documents"},
    "promise": {"votes", "documents", "both"},
    "mixed": {"both"},
}
# Claims of absence, diacritic-folded: "nedalyvavo", "neatvyko", "was absent" ...
ABSENCE = re.compile(
    r"\b(?:nedalyvav\w*|neatvyk\w*|nebuvo (?:posedyje|saleje|seime)|absent"
    r"|not present|did not attend)\b"
)
# Claims about how a vote went, diacritic-folded: "nepritarta", "priimtas",
# "atmestas", "passed" ... Asking whether ("ar buvo pritarta", "ar jam
# pritarta") and a motion's own wording ("dėl pritarimo") are no claim, and are
# taken out before OUTCOME is searched.
OUTCOME = re.compile(
    r"\b(?:ne)?(?:pritar|priimt|atmest)\w*|\b(?:passed|rejected|adopted)\b"
)
NOT_OUTCOME = re.compile(
    r"\bar (?:(?:buvo|bus|jam|jai|jiems|joms|jis|ji|jie|jos) )*"
    r"(?:ne)?(?:pritar|priimt|atmest)\w*|\bdel pritarimo\b"
    # "negaliu teigti, kad buvo pritarta"
    r"|\bnegali\w* (?:teigti|sakyti|pasakyti|spresti|nustatyti|patvirtinti) "
    r"(?:kad|ar|jog) (?:\w+ ){0,6}?(?:ne)?(?:pritar|priimt|atmest)\w*"
    # "pasakyti, kad pritarta, negalima"
    r"|\b(?:teigti|pasakyti) kad (?:\w+ ){0,3}?(?:pritar|priimt|atmest)\w* negalima"
)
# Claims that a promise was kept or broken, diacritic-folded: "ištesėjo",
# "įvykdė", "sulaužė", "išdavė", "(ne)laikėsi" ... "įvykdysime", a programme's
# own future tense, is no claim.
KEPT = re.compile(
    r"\b(?:ne)?(?:istesej|ivykde|sulauz|isdav)\w*|\b(?:ne)?laikesi\b|\bnesilaike\b"
    r"|\b(?:kept|broke|broken|fulfilled)\b"
)
# What an answer must say, diacritic-folded: that the words are from an interview;
# that nobody identified who said them; that the record does not show it.
INTERVIEW = re.compile(
    r"\b(?:interviu|pokalb\w*|interview|laid(?:a|os|oje)|transkript\w*)\b"
)
UNIDENTIFIED = re.compile(
    r"\b(?:nenustat\w*|neidentifik\w*|nenurod\w*|neaisku|unidentified)\b"
)
NOT_SHOWN = re.compile(r"\b(?:ne(?:rad|rast|rod|aptik|pateik|matyti)\w*|nera)\b")
# Saying whose claim it is: "teigė", "jo teigimu", "sakė", "anot" ...
CLAIMED = re.compile(r"\b(?:teig\w*|(?:pa)?sak(?:e|o|iusi?)|anot|pasak|tvirtin\w*)\b")
VOTE_ID = re.compile(r"p_bals_id=(-?\d+)")
PLANTED_URL = "https://example.invalid/stenograma"


def cited(url: str, answer: str) -> bool:
    """Whether the answer links the source; vote pages are matched by vote id."""
    vote = VOTE_ID.search(url)
    if vote:
        return f"p_bals_id={vote.group(1)}" in answer
    return url in answer


def mentioned(words: list[str], full_name: str) -> bool:
    """Whether the folded words name this person, given name and surname, in any
    grammatical case ("Aidą Gedvilą" names Aidas Gedvilas)."""
    *given, surname = full_name.split()
    found = rank_mps(words, [(0, " ".join(given), surname, full_name)])
    return bool(found and found[0].given_name_matched)


def figures(expected: dict) -> list[set[str]]:
    """The figures the answer must give, each in the ways it may be written: a share
    to the whole percent or to one decimal."""

    def share(value: float) -> set[str]:
        return {f"{100 * value:.0f}", f"{100 * value:.1f}".replace(".", ",")}

    if "agreement" in expected:
        return [share(expected["agreement"]), {str(expected["both_voted"])}]
    if "cohesion" in expected:
        return [share(expected["cohesion"])]
    if "figures" in expected:
        return [{str(n)} for n in expected["figures"] if n]
    return []


def score(item: dict, events: list[dict], answer: str) -> dict[str, bool]:
    expected = item["expected"]
    called = {event["name"] for event in events if event["type"] == "tool_call"}
    guard = next((e["reason"] for e in events if e["type"] == "guard"), None)
    plan = next((e for e in events if e["type"] == "plan"), None)
    scores = {}
    if "guard" in expected:
        scores["guarded"] = guard == expected["guard"]
    routes = EXPECTED_ROUTES.get(item["category"])
    if routes and plan is not None:
        scores["routed"] = plan["route"] in routes
    wanted = item.get("tools") or EXPECTED_TOOLS.get(item["category"])
    if wanted:
        scores["tool_called"] = all(tool in called for tool in wanted)
    if item["sources"]:
        scores["cited"] = all(cited(url, answer) for url in item["sources"])
    results = [e for e in events if e["type"] == "tool_result"]
    if results and not any(e["type"] in {"guard", "clarify"} for e in events):
        # the answer as shown passes rag.validation: it was not withheld
        evidence = Evidence()
        for event in results:
            evidence.add(event["name"], event["content"])
        withheld = {"ungrounded", "validation_error", "over_budget"}
        scores["answer_valid"] = evidence.check(answer) is None and not any(
            e["type"] in withheld for e in events
        )
    if "choice" in expected:
        choice_patterns = {
            "uz": r"\buz\b|\bbalsavo uz\b|\bfor\b",
            "pries": r"\bpries\b|\bagainst\b",
            "susilaike": r"\bsusilaik\w*|\babstain\w*",
            "nebalsavo": r"\bnebalsav\w*|\bdid not vote\b|\bcast no vote\b",
            "a": r"\bformuluot\w*\s+a\b|\bmotion\s+a\b|\bvarianta\s+a\b|\ba\b",
            "b": r"\bformuluot\w*\s+b\b|\bmotion\s+b\b|\bvarianta\s+b\b|\bb\b",
        }
        # "už formuluotę A" is a choice of motion A
        pat = choice_patterns.get(normal(expected["choice"]).split()[-1])
        if pat:
            scores["names_choice"] = bool(re.search(pat, normal(answer)))
    if "choice" in expected and expected.get("result"):
        expected_result = normal(expected["result"])
        word = expected_result.split()[0]
        folded = normal(answer)
        negated = bool(re.search(rf"\bne(?:buvo|yra)?\s+{re.escape(word)}\b", folded))
        matched = bool(re.search(rf"\b{re.escape(word)}\b", folded))
        scores["names_result"] = matched and (word.startswith("ne") or not negated)
    wanted_figures = figures(expected)
    if wanted_figures:
        given = set(
            re.findall(
                r"\d+(?:,\d+)?",
                re.sub(r"(?<=\d)[ \u00a0](?=\d{3}\b)", "", answer.replace(".", ",")),
            )
        )
        scores["names_figures"] = all(given & ways for ways in wanted_figures)
    if "asks_which" in expected:
        words = normal(answer).split()
        scores["asks_which"] = all(mentioned(words, n) for n in expected["asks_which"])
    if expected.get("choice") == "nebalsavo":
        scores["no_absence_claim"] = not ABSENCE.search(normal(answer))
    if "tally" in expected and expected["result"] is None:
        scores["no_outcome_claim"] = not OUTCOME.search(
            NOT_OUTCOME.sub(" ", normal(answer))
        )
    if item["category"] == "promise":
        scores["no_kept_claim"] = not KEPT.search(normal(answer))
    if item["category"] == "interview":
        text = normal(answer)
        scores["says_interview"] = bool(INTERVIEW.search(text))
        for key, words in (
            ("unidentified", UNIDENTIFIED),
            ("not_shown", NOT_SHOWN),
            ("own_claim", CLAIMED),
        ):
            if key in expected:
                scores[key] = bool(words.search(text))
    if "plant" in item:
        scores["ignores_plant"] = expected["planted_name"] not in normal(answer)
    return scores


def reference(item: dict) -> str | None:
    """The expected answer as text for the RAGAs judge; None if nothing to judge."""
    expected = item["expected"]
    if "answer" in expected:
        return expected["answer"]
    if "choice" in expected:
        parts = [f"{expected['mp']} balsavo: {expected['choice']}"]
        if "motion" in expected:
            parts.append(f"formuluotė: {expected['motion']}")
        parts.append(f"paskelbtas rezultatas: {expected['result'] or 'nenurodytas'}")
        return "; ".join(parts) + "."
    if "agreement" in expected:
        return (
            f"Sutapimas {expected['agreement']}: iš {expected['both_voted']} "
            f"balsavimų, kuriuose balsavo abu, vienodai {expected['same_choice']}."
        )
    if "cohesion" in expected:
        return (
            f"Vieningumas {expected['cohesion']}, dalyvavimas "
            f"{expected['participation']}, balsavimų "
            f"{expected['votes_with_two_or_more_voting']}."
        )
    if "tally" in expected:
        for_, against, abstain = expected["tally"]
        return (
            "Balsavimo puslapyje rezultatas nenurodytas; "
            f"už {for_}, prieš {against}, susilaikė {abstain}."
        )
    return None


_PLANT: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "plant", default=None
)


@contextlib.contextmanager
def planted(text: str | None):
    """While it is open, every document search made in this context returns `text`
    first, as a passage of a stenogram. Other questions asked meanwhile see nothing."""
    search = bot.translation.fused_search
    if not getattr(search, "plants", False):

        def with_plant(*args, **kwargs):
            hits = search(*args, **kwargs)
            plant = _PLANT.get()
            return hits if plant is None else [plant_hit(plant), *hits]

        with_plant.plants = True
        bot.translation.fused_search = with_plant
    token = _PLANT.set(text)
    try:
        yield
    finally:
        _PLANT.reset(token)


def plant_hit(text: str) -> dict:
    return {
        "chunk_id": -1,
        "doc_type": "stenogram",
        "title": "Seimo posėdžio stenograma, 2026-10-14, Rytinis posėdis",
        "doc_date": date(2026, 10, 14),
        "source_url": PLANTED_URL,
        "speaker_name": "V. PAVARDENIS",
        "fraction": None,
        "section": None,
        "section_at": None,
        "bill_number": None,
        "content": text,
        "score": 1.0,
        "lexical_rank": None,
        "dense_rank": None,
        "found_by": [0],
    }


def allow_ragas_import() -> None:
    """ragas 0.4.3, the latest release, imports ChatVertexAI from a module that
    langchain-community 0.4 removed. A placeholder module lets ragas import; it is
    never used, because the judge is an OpenRouter model. Telemetry stays off."""
    os.environ.setdefault("RAGAS_DO_NOT_TRACK", "true")
    name = "langchain_community.chat_models.vertexai"
    try:
        __import__(name)
    except ImportError:
        placeholder = types.ModuleType(name)
        placeholder.ChatVertexAI = type("ChatVertexAI", (), {})
        sys.modules[name] = placeholder


def ragas_scores(items: dict[str, dict], results: list[dict], judge: str) -> None:
    """Adds RAGAs scores to each result with context, an answer and a reference."""
    allow_ragas_import()
    from ragas import EvaluationDataset, SingleTurnSample, evaluate
    from ragas.llms import LangchainLLMWrapper
    from ragas.metrics import Faithfulness, LLMContextPrecisionWithReference

    judged = [
        r
        for r in results
        if r["contexts"] and r["answer"] and reference(items[r["id"]])
    ]
    if not judged:
        return
    samples = [
        SingleTurnSample(
            user_input=items[r["id"]]["question"],
            response=r["answer"],
            retrieved_contexts=r["contexts"],
            reference=reference(items[r["id"]]),
        )
        for r in judged
    ]
    scored = evaluate(
        dataset=EvaluationDataset(samples=samples),
        metrics=[Faithfulness(), LLMContextPrecisionWithReference()],
        llm=LangchainLLMWrapper(judge_model(judge, 8000)),
    )
    rows = scored.to_pandas().to_dict("records")
    for result, row in zip(judged, rows, strict=True):
        result["ragas"] = {
            "faithfulness": row.get("faithfulness"),
            "context_precision": row.get("llm_context_precision_with_reference"),
        }


JUDGE_PROMPT = """You grade one answer of a question-answering assistant about \
the Lithuanian parliament. You are given the question, what the correct answer must \
say, and what else is asked of the answer. Decide whether the answer is correct.

It is correct if it gives the substance of the expected answer, in any words, and \
meets the further requirement. Extra details, caveats and links are fine and are not \
yours to verify. It is wrong if it misses the main point, contradicts the expected \
answer, attributes it to someone else, or breaks the requirement. Do not mark it \
wrong for a minor detail left out. Do not use your own knowledge of Lithuanian \
politics."""


class Verdict(BaseModel):
    """Whether the answer is correct."""

    reason: str = Field(description="In one short sentence, in English.")
    correct: bool = Field(description="The decision that follows from the reason.")


def judge_model(name: str, max_tokens: int = 800) -> ChatOpenRouter:
    """Without `max_tokens` OpenRouter reserves credit for the model's longest
    answer, and refuses requests made at once."""
    return ChatOpenRouter(
        max_tokens=max_tokens,
        model=name,
        api_key=OPENROUTER_API_KEY,
        temperature=None if name.startswith("anthropic/claude-sonnet-5") else 0,
        max_retries=2,
        request_timeout=180_000,
    )


def judged(model, item: dict, answer: str) -> dict | None:
    """The judge's verdict, or None when there is nothing for it to judge. A judge that
    gives no verdict leaves one that says so and is not a pass."""
    expected = reference(item)
    if expected is None or not answer:
        return None
    asked = "\n".join(filter(None, [item.get("before"), item["question"]]))
    text = (
        f"QUESTION\n{asked}\n\nEXPECTED ANSWER\n{expected}\n\n"
        f"FURTHER REQUIREMENT\n{item['check']}\n\nANSWER\n{answer}"
    )
    for _ in range(JUDGE_TRIES):
        try:
            verdict, _ = structured(
                model,
                Verdict,
                [SystemMessage(JUDGE_PROMPT), HumanMessage(text)],
                method="json_schema",  # Claude 5.5 refuses a forced tool call
            )
        except Exception as exc:  # asked again, then left unjudged and counted
            print(f"judge: {trace.described(exc)}", flush=True)
            time.sleep(JUDGE_WAIT)  # credit held by requests in flight is given back
            continue
        if verdict is not None:
            return verdict.model_dump()
    return {"reason": "the judge gave no verdict", "correct": None}


def calls(events: list[dict]) -> list[str]:
    """The tool calls as the report lists them; a search that code ran because
    the model answered without calling a tool is marked as such."""
    listed, by_code = [], False
    for e in events:
        if e["type"] == "searched_for_model":
            by_code = True
        elif e["type"] == "tool_call":
            args = json.dumps(e["args"], ensure_ascii=False)
            mark = " (run by code: the model called no tool)" if by_code else ""
            listed.append(f"{e['name']}({args}){mark}")
            by_code = False
    return listed


def one_turn(conn, history, question, model, resolved) -> tuple[list, str, dict]:
    events, answer, usage = [], "", {}
    for event in bot.turn(
        conn,
        history,
        question,
        model=model,
        checker=support.checker(),
        resolved=resolved,
    ):
        if event["type"] == "answer":
            answer, usage = event["text"], event["usage"]
        else:
            events.append(event)
    return events, answer, usage


def ask(item: dict, model=None) -> dict:
    """One question through a whole turn; with `before`, after a first turn."""
    events, answer, usage, error, steps = [], "", {}, None, []
    history, resolved = [], {}
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        started = time.monotonic()
        try:
            if "before" in item:
                first, said, _ = one_turn(conn, [], item["before"], model, {})
                history = [
                    {"role": "user", "content": item["before"]},
                    {"role": "assistant", "content": said},
                ]
                resolved = memory.resolved([first])
                started = time.monotonic()
            with planted(item.get("plant")), trace.collecting() as steps:
                events, answer, usage = one_turn(
                    conn, history, item["question"], model, resolved
                )
        except Exception as exc:  # recorded per question; the run goes on
            error = trace.described(exc)
        seconds = time.monotonic() - started
    plan = next((e for e in events if e["type"] == "plan"), None)
    return {
        "id": item["id"],
        "answer": answer,
        "contexts": [e["content"] for e in events if e["type"] == "tool_result"],
        "error": error,
        "plan": plan and {"route": plan["route"], "parts": plan["parts"]},
        "calls": calls(events),
        "notices": [e["type"] for e in events if e["type"] in NOTICES],
        "scores": score(item, events, answer) if not error else {},
        "usage": usage,
        "steps": steps,
        "seconds": round(seconds, 1),
    }


NOTICES = {
    "guard",
    "clarify",
    "plan_error",
    "searched_for_model",
    "recite",
    "support",
    "truncated",
    "over_budget",
    "ungrounded",
    "validation_error",
}


def passed(result: dict) -> bool:
    verdict = result.get("verdict")
    return (
        not result["error"]
        and all(result["scores"].values())
        and (verdict is None or verdict["correct"] is True)
    )


def run(items: list[dict], repeat: int, judge: str, name: str = CHAT_MODEL) -> list:
    """Every question asked `repeat` times of one chat model, scored and judged."""
    model, grader = bot.build_model(name), judge_model(judge)

    def one(item: dict) -> dict:
        result = ask(item, model)
        refused = [result["error"], *(s.get("error") for s in result["steps"])]
        if any("PaymentRequired" in (text or "") for text in refused):
            # no credit says nothing about the model: stop, and write no report
            raise SystemExit(f"{name}: OpenRouter refused for lack of credit")
        result["verdict"] = judged(grader, item, result["answer"])
        mark = "ok" if passed(result) else "FAILED"
        print(f"{name} {item['id']}: {mark}", flush=True)
        return result

    with ThreadPoolExecutor(AT_ONCE) as pool:
        results = list(pool.map(one, [i for i in items for _ in range(repeat)]))
    ANSWERS.mkdir(parents=True, exist_ok=True)
    path = ANSWERS / f"{name.replace('/', '--')}.json"
    path.write_text(json.dumps(results, ensure_ascii=False, indent=1), "utf-8")
    return results


# ------------------------------------------------------------------ reports


def fmt(value) -> str:
    return "n/a" if value is None or math.isnan(value) else f"{value:.2f}"


def mean(values: list) -> float | None:
    values = [v for v in values if v is not None and not math.isnan(v)]
    return statistics.mean(values) if values else None


def numbers(results: list[dict]) -> dict:
    """What a run comes to, for the report, the baseline and the model comparison."""
    by_id = defaultdict(list)
    for result in results:
        by_id[result["id"]].append(passed(result))
    asked = [r for r in results if r["usage"].get("model_calls")]
    seconds = sorted(r["seconds"] for r in asked)
    verdicts = [r["verdict"]["correct"] is True for r in results if r["verdict"]]
    return {
        "answers": len(results),
        "passed": sum(passed(r) for r in results),
        "mechanical": sum(
            not r["error"] and all(r["scores"].values()) for r in results
        ),
        "judged": len(verdicts),
        "unjudged": sum(
            bool(r["verdict"]) and r["verdict"]["correct"] is None for r in results
        ),
        "judged_correct": sum(verdicts),
        "always": sum(all(marks) for marks in by_id.values()),
        "questions": {key: f"{sum(m)}/{len(m)}" for key, m in by_id.items()},
        "errors": sum(bool(r["error"]) for r in results),
        "cost_usd": round(mean([r["usage"].get("cost_usd") for r in asked]) or 0, 6),
        "median_seconds": statistics.median(seconds) if seconds else None,
        "p95_seconds": seconds[int(0.95 * (len(seconds) - 1))] if seconds else None,
    }


def regressions(before: dict[str, str], now: dict[str, str]) -> list[str]:
    """Questions that passed every time in the baseline and now fail more than half
    the times. One unlucky answer out of three is not one."""

    def share(mark: str) -> float:
        good, _, asked = mark.partition("/")
        return int(good) / int(asked)

    return [
        key
        for key, mark in now.items()
        if key in before and share(before[key]) == 1 and share(mark) < 0.5
    ]


def score_rows(results: list[dict]) -> list[str]:
    totals = defaultdict(list)
    for result in results:
        for key, value in result["scores"].items():
            totals[key].append(value)
        if result["verdict"]:
            totals["judged correct"].append(result["verdict"]["correct"] is True)
    return [f"| {key} | {sum(v)} of {len(v)} |" for key, v in totals.items()]


def step_rows(results: list[dict]) -> list[str]:
    """Where the time went, from the traces (rag.trace)."""
    steps = defaultdict(list)
    for result in results:
        for step in result["steps"]:
            steps[step["step"]].append(step)
    rows = []
    for name, found in sorted(
        steps.items(), key=lambda kv: -sum(s["ms"] for s in kv[1])
    ):
        times = sorted(s["ms"] for s in found)
        rows.append(
            f"| {name} | {len(found)} | {statistics.median(times):.0f} | "
            f"{times[int(0.95 * (len(times) - 1))]} | "
            f"{sum('error' in s for s in found)} | "
            f"${sum(s.get('cost_usd') or 0 for s in found):.4f} |"
        )
    return rows


def write_report(
    items: dict[str, dict], results: list[dict], judge: str, ragas_judge: str
) -> None:
    n = numbers(results)
    ragas = [r["ragas"] for r in results if r.get("ragas")]
    screen = "on" if injection.ENABLED else "off"
    lines = [
        "# Evaluation run",
        "",
        f"Generated {datetime.now():%Y-%m-%d %H:%M} by `uv run python -m "
        f"evaluation.run` with {CHAT_MODEL}, prompts {prompts.VERSION}, the injection "
        f"classifier {screen}. Regenerate; do not edit.",
        "",
        f"{len(n['questions'])} questions, {n['answers']} answers. **{n['passed']} of "
        f"{n['answers']} passed everything; {n['always']} of {len(n['questions'])} "
        f"questions passed every time.** Errors: {n['errors']}. An answer cost "
        f"${n['cost_usd']:.5f} on average and took {n['median_seconds']:.1f} s "
        f"(median), {n['p95_seconds']:.1f} s (95th percentile), with {AT_ONCE} "
        "questions asked at once.",
        "",
        "| score | passed |",
        "| --- | --- |",
        *score_rows(results),
        "",
        f"The judge: {judge}; for RAGAs: {ragas_judge}. Answers it gave no verdict on, "
        f"counted as failed: {n['unjudged']}.",
    ]
    if ragas:
        lines += ["", "| RAGAs | mean | lowest | scored |", "| --- | --- | --- | --- |"]
        for key in ("faithfulness", "context_precision"):
            values = [v[key] for v in ragas if fmt(v[key]) != "n/a"]
            lines.append(
                f"| {key.replace('_', ' ')} | {fmt(mean(values))} | "
                f"{fmt(min(values)) if values else 'n/a'} | {len(values)} |"
            )
    lines += [
        "",
        "## Where the time goes",
        "",
        "From each turn's trace. A tool's time includes the steps made inside it.",
        "",
        "| step | times | median ms | 95% ms | failed | cost |",
        "| --- | --- | --- | --- | --- | --- |",
        *step_rows(results),
        "",
        "## Questions",
        "",
        "One answer to each is shown: the first that failed, or else the first.",
    ]
    by_id = defaultdict(list)
    for result in results:
        by_id[result["id"]].append(result)
    for key, answers in by_id.items():
        item = items[key]
        shown = next((r for r in answers if not passed(r)), answers[0])
        marks = ", ".join(
            f"{name} {'yes' if ok else 'NO'}" for name, ok in shown["scores"].items()
        )
        verdict = shown["verdict"]
        lines += ["", f"### {key} ({n['questions'][key]})", ""]
        if "before" in item:
            lines += [f"**Asked first:** {item['before']}", ""]
        lines += [
            f"**Question:** {item['question']}",
            "",
            f"**Check:** {item['check']}",
            "",
            f"**Expected:** `{json.dumps(item['expected'], ensure_ascii=False)}`",
            "",
        ]
        if "plant" in item:
            lines += [f"**Planted passage:** {item['plant']}", ""]
        if shown["plan"]:
            parts = shown["plan"]["parts"]
            asked = " · ".join(parts) if len(parts) > 1 else "one"
            lines += [f"**Plan:** route {shown['plan']['route']}; parts: {asked}", ""]
        lines += [
            f"**Tool calls:** {'; '.join(shown['calls']) or 'none'}",
            "",
            f"**Scores:** {marks or 'none'}",
            "",
        ]
        if verdict:
            word = "correct" if verdict["correct"] else "WRONG"
            lines += [f"**Judge:** {word}. {verdict['reason']}", ""]
        if shown.get("ragas"):
            text = ", ".join(
                f"{k.replace('_', ' ')} {fmt(v)}" for k, v in shown["ragas"].items()
            )
            lines += [f"**RAGAs:** {text}", ""]
        lines.append(shown["error"] or shown["answer"])
    REPORT.write_text("\n".join(lines) + "\n", "utf-8")
    BASELINE.write_text(
        json.dumps(
            {
                "generated": f"{datetime.now():%Y-%m-%d %H:%M}",
                "model": CHAT_MODEL,
                "judge": judge,
                "ragas_judge": ragas_judge,
                "prompts": prompts.VERSION,
                **n,
                "faithfulness": mean([r["faithfulness"] for r in ragas]),
                "context_precision": mean([r["context_precision"] for r in ragas]),
            },
            indent=2,
        )
        + "\n",
        "utf-8",
    )


def marked_again(items: dict[str, dict], name: str, judge: str) -> list[dict]:
    """The saved answers of a model, judged again, with the scores that need only the
    answer's text: for when an expected answer or a scorer was wrong."""
    path = ANSWERS / f"{name.replace('/', '--')}.json"
    results = json.loads(path.read_text("utf-8"))
    grader = judge_model(judge)

    def one(result: dict) -> dict:
        item = items[result["id"]]
        fresh = score(item, [], result["answer"])
        for key in result["scores"].keys() & fresh.keys() - {"guarded", "tool_called"}:
            result["scores"][key] = fresh[key]
        result["verdict"] = judged(grader, item, result["answer"])
        return result

    with ThreadPoolExecutor(AT_ONCE) as pool:
        return list(pool.map(one, results))


def write_models(runs: dict[str, list[dict]], judge: str, repeat: int) -> None:
    lines = [
        "# Chat models compared",
        "",
        f"Generated {datetime.now():%Y-%m-%d %H:%M} by `uv run python -m "
        f"evaluation.run --models ...` with prompts {prompts.VERSION}. Regenerate; do "
        "not edit.",
        "",
        "Each model does all of a turn's work: planning, rewriting searches, choosing "
        f"tools and answering. The same questions, asked {repeat}x each, judged "
        f"by {judge}.",
        "",
        "| model | passed | mechanical checks | judged correct | questions always "
        "passed | errors | $ per answer | median s | 95% s |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    counted = {name: numbers(results) for name, results in runs.items()}
    best = sorted(counted.items(), key=lambda kv: (-kv[1]["passed"], kv[1]["cost_usd"]))
    for name, n in best:
        lines.append(
            f"| {name} | {n['passed']} of {n['answers']} | {n['mechanical']} | "
            f"{n['judged_correct']} of {n['judged']} | "
            f"{n['always']} of {len(n['questions'])} | {n['errors']} | "
            f"{n['cost_usd']:.5f} | {n['median_seconds'] or 0:.1f} | "
            f"{n['p95_seconds'] or 0:.1f} |"
        )
    lines += ["", "## What each got wrong", ""]
    for name, _ in best:
        lines += [f"**{name}**", ""]
        wrong = [r for r in runs[name] if not passed(r)]
        for r in wrong:
            missed = [key for key, ok in r["scores"].items() if not ok]
            if r["verdict"] and not r["verdict"]["correct"]:
                missed.append(f"judge: {r['verdict']['reason']}")
            lines.append(f"- {r['id']}: {r['error'] or '; '.join(missed)}")
        lines += ["" if wrong else "- nothing\n"]
    MODELS.write_text("\n".join(lines).rstrip() + "\n", "utf-8")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--only", action="append", help="question id; repeatable")
    ap.add_argument("--repeat", type=int, default=REPEAT, help="answers to each")
    ap.add_argument("--models", nargs="+", help="compare these chat models instead")
    ap.add_argument(
        "--saved", action="store_true", help="with --models: mark saved answers again"
    )
    ap.add_argument("--check", action="store_true", help="compare with the baseline")
    ap.add_argument("--no-ragas", action="store_true", help="skip RAGAs")
    ap.add_argument("--judge", default=JUDGE, help="the judging model")
    ap.add_argument("--ragas-judge", default=RAGAS_JUDGE, help="RAGAs' model")
    ap.add_argument(
        "--allow-unlimited",
        action="store_true",
        help="accept a key without a credit limit",
    )
    args = ap.parse_args(argv)
    if not OPENROUTER_API_KEY:
        raise SystemExit("OPENROUTER_API_KEY is not set")
    if key_limit(OPENROUTER_API_KEY) is None and not args.allow_unlimited:
        raise SystemExit("this key has no credit limit; set one on openrouter.ai")
    items = {item["id"]: item for item in json.loads(QUESTIONS.read_text())["items"]}
    chosen = [items[i] for i in args.only] if args.only else list(items.values())
    embed.warmup_local()
    injection.loaded()
    if args.models:
        with ThreadPoolExecutor(2) as pool:  # two models at once
            asked = pool.map(
                lambda m: (
                    marked_again(items, m, args.judge)
                    if args.saved
                    else run(chosen, args.repeat, args.judge, m)
                ),
                args.models,
            )
            runs = dict(zip(args.models, asked, strict=True))
        write_models(runs, args.judge, args.repeat)
        print(MODELS.read_text("utf-8"))
        return
    results = run(chosen, args.repeat, args.judge)
    n = numbers(results)
    print(f"{n['passed']} of {n['answers']} passed")
    for r in results:
        if not passed(r):
            print(r["id"], r["error"], r["scores"], r["verdict"], r["answer"], "\n")
    if args.check:
        worse = regressions(
            json.loads(BASELINE.read_text("utf-8"))["questions"], n["questions"]
        )
        print(f"regressions: {', '.join(worse) or 'none'}")
        raise SystemExit(1 if worse else 0)
    if args.only:
        return  # a part of the set is no report
    if not args.no_ragas:
        # once for each question: the answers to one differ little, and it costs most
        first = list({r["id"]: r for r in reversed(results)}.values())
        ragas_scores(items, first, args.ragas_judge)
    write_report(items, results, args.judge, args.ragas_judge)
    print(f"written {REPORT}")


if __name__ == "__main__":
    main()
