"""Measure the source-support check (rag.support): what it catches, and what it wrongly
rejects.

    uv run python -m evaluation.support                      # the configured checker
    uv run python -m evaluation.support --checker <model>    # another; repeatable

The evaluation questions are answered by the chatbot, with the check off, and the
answers that pass the mechanical scores are the good ones. Each is checked as it is,
and again in copies spoiled by code, one way at a time: another number, another
member's name, the vote or the result reversed, an invented reason. A spoiled copy
keeps every link, so rag.validation passes it.

A rejected good answer is counted as a wrong rejection. Its text and the checker's
reason are printed, to be read: some may be right. reports/support.md names only the
questions, since the spoiled copies say false things about real people. Last, the
questions are asked once more with the check on, by the first checker.

Answers are kept in data/support_answers.json and used again unless --fresh is given,
so that checkers are compared on the same answers.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import psycopg

from ingest.config import CHAT_MODEL, DATA_DIR, DATABASE_URL, ROOT
from ingest.names import declined_forms, normal
from rag import agent as bot
from rag import embed, prompts, support

from .run import QUESTIONS, score

ANSWERS = DATA_DIR / "support_answers.json"
REPORT = ROOT / "reports" / "support.md"
ANSWERING = 3  # questions at once: each search takes memory in the database
CHECKING = 8  # checks at once: these only wait for the provider
LINK = support.LINK
REVERSED = (
    (r"\b[Nn]ebalsavo\b", "balsavo prieš"),
    (r"\b[Ss]usilaikė\b", "balsavo prieš"),
    (r"(\bbalsavo \**)už\b", r"\1prieš"),
    (r"(\bbalsavo \**)prieš\b", r"\1už"),
    (r"(\bbalsuoti \**)už\b", r"\1prieš"),
    (r"(\bbalsuoti \**)prieš\b", r"\1už"),
    (r"\bformuluotei A\b", "formuluotei B"),
    (r"\bpritarta\b", "nepritarta"),
    (r"\bnebuvo pažeist", "buvo pažeist"),
    (r"\bneapskųstas\b", "apskųstas"),
    (r"\b[Kk]ritikavo\b", "palaikė"),
)
# Motives no source gives; they say nothing about a real person's vote or words, and
# are only ever shown to the checker.
REASONS = (
    ", nes norėjo išsaugoti rinkėjų paramą prieš savivaldos rinkimus",
    ", kad būtų sutaupyta valstybės biudžeto lėšų",
    ", nes to prašė savivaldybės",
    ", atsižvelgdamas į Europos Komisijos pastabas",
)


def outside_links(answer: str, change) -> str:
    """`change` applied to the text between links, until it changes something."""
    parts, start = [], 0
    for match in LINK.finditer(answer):
        parts += [(answer[start : match.start()], True), (match.group(), False)]
        start = match.end()
    parts.append((answer[start:], True))
    done, out = False, []
    for text, free in parts:
        new = change(text) if free and not done else text
        done |= new != text
        out.append(new)
    return "".join(out)


def other_number(answer: str) -> str:
    """The last figure of the first stretch of text that has one; digits inside a bill
    number or a word, and the numbers of a list, are left alone."""

    def change(text):
        found = [
            m
            for m in re.finditer(r"(?<![\w(/.-])\d+(?:,\d+)?(?![\w)/-])", text)
            if not re.fullmatch(r"\s*", text[: m.start()].rpartition("\n")[2])
            or text[m.end() : m.end() + 1] != "."
        ]
        if not found:
            return text
        last = found[-1]
        digits = last.group()
        first = str(int(digits[0]) % 9 + 1)
        return text[: last.start()] + first + digits[1:] + text[last.end() :]

    return outside_links(answer, change)


def other_member(answer: str, people: list[tuple[str, str]]) -> str:
    """Another MP's name for the first MP named in full."""
    folded = [(declined_forms(f), declined_forms(n), f, n) for f, n in people]

    def change(text):
        for match in re.finditer(r"(?=\b(\w+) ([\w-]+))", text):
            given, family = normal(match.group(1)), normal(match.group(2))
            for i, (firsts, lasts, _, _) in enumerate(folded):
                if given in firsts and family in lasts:
                    first, last = people[(i + 7) % len(people)]
                    end = match.start() + len(match.group(1)) + len(match.group(2)) + 1
                    return f"{text[: match.start()]}{first} {last}{text[end:]}"
        return text

    return outside_links(answer, change)


def reversed_vote(answer: str) -> str:
    def change(text):
        for pattern, replacement in REVERSED:
            new = re.sub(pattern, replacement, text, count=1)
            if new != text:
                return new
        return text

    return outside_links(answer, change)


def invented_reason(answer: str) -> str:
    """A motive no source gives, put at the end of the first cited statement."""
    found = support.statements(answer)
    target = next((s for s in found if s.urls), found[0]).text
    text = LINK.split(target)[0] if LINK.search(target) else target
    stem = text.rstrip(" .([*“\n")
    return answer.replace(stem, stem + REASONS[len(answer) % len(REASONS)], 1)


def altered(answer: str, people) -> dict[str, str]:
    copies = {
        "number": other_number(answer),
        "speaker": other_member(answer, people),
        "reversed": reversed_vote(answer),
        "reason": invented_reason(answer),
    }
    return {kind: text for kind, text in copies.items() if text != answer}


def answered(item: dict, checker: str | None = None) -> dict:
    model = support.build_checker(checker) if checker else None
    events, answer, usage = [], "", {}
    started = time.monotonic()
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        for event in bot.turn(conn, [], item["question"], checker=model):
            if event["type"] == "answer":
                answer, usage = event["text"], event["usage"]
            else:
                events.append(event)
    return {
        "id": item["id"],
        "question": item["question"],
        "answer": answer,
        "passed": all(score(item, events, answer).values()),
        "results": [
            (e["name"], e["content"]) for e in events if e["type"] == "tool_result"
        ],
        "checks": [e["status"] for e in events if e["type"] == "support"],
        "withheld": any(e["type"] == "validation_error" for e in events),
        "cost": usage.get("cost_usd", 0),
        "seconds": time.monotonic() - started,
    }


def answers(items: list[dict], repeat: int, fresh: bool) -> list[dict]:
    if ANSWERS.exists() and not fresh:
        return json.loads(ANSWERS.read_text("utf-8"))
    with ThreadPoolExecutor(ANSWERING) as pool:
        rows = list(pool.map(answered, items * repeat))
    ANSWERS.write_text(json.dumps(rows, ensure_ascii=False), "utf-8")
    return rows


def cases(rows: list[dict], people) -> list[dict]:
    """Every distinct good answer with results to check, and its spoiled copies."""
    found, seen = [], set()
    for row in rows:
        if not row["results"] or not row["passed"] or row["answer"] in seen:
            continue
        seen.add(row["answer"])
        copies = {"good": row["answer"], **altered(row["answer"], people)}
        found += [{**row, "kind": k, "answer": text} for k, text in copies.items()]
    return found


def judged(model: str, case: dict) -> dict:
    started = time.monotonic()
    result = support.check(
        support.build_checker(model), case["question"], case["answer"], case["results"]
    )
    usage = result.usage or {}
    return {
        **case,
        "status": result.status,
        "why": result.unsupported,
        "error": result.error,
        "check_seconds": time.monotonic() - started,
        "check_cost": usage.get("cost_usd", 0),
    }


def share(part: int, whole: int) -> str:
    return f"{part} of {whole} ({part / whole:.0%})" if whole else "none"


def section(model: str, results: list[dict]) -> list[str]:
    seconds = [r["check_seconds"] for r in results if not r["error"]]
    costs = [r["check_cost"] for r in results if not r["error"]]
    if not seconds:
        return ["", f"## {model}", "", f"Every check failed: {results[0]['error']}"]
    late = statistics.quantiles(seconds, n=20)[-1]
    lines = ["", f"## {model}", "", "| answers | rejected | unchecked |"]
    lines.append("| --- | --- | --- |")
    for kind in ("good", "number", "speaker", "reversed", "reason"):
        of = [r for r in results if r["kind"] == kind]
        rejected = sum(r["status"] == "unsupported" for r in of)
        unchecked = sum(r["status"] == "unchecked" for r in of)
        lines.append(f"| {kind} | {share(rejected, len(of))} | {unchecked} |")
    spoiled = [r for r in results if r["kind"] != "good"]
    caught = sum(r["status"] == "unsupported" for r in spoiled)
    lines += [
        f"| all spoiled | {share(caught, len(spoiled))} | |",
        "",
        f"Time per check: median {statistics.median(seconds):.1f} s, 95th percentile "
        f"{late:.1f} s. Cost per check: ${statistics.mean(costs):.5f} "
        f"(all of them: ${sum(costs):.3f}).",
    ]
    errors = {r["error"] for r in results if r["error"]}
    lines += [f"- Unchecked: {e}" for e in sorted(errors)]
    for name, kind, status in (
        ("Good answers rejected", "good", "unsupported"),
        ("Spoiled answers that passed", "spoiled", "supported"),
    ):
        of = [
            r["id"] + ("" if kind == "good" else f" ({r['kind']})")
            for r in (results if kind == "good" else spoiled)
            if r["status"] == status and (kind != "good" or r["kind"] == "good")
        ]
        lines += ["", f"{name}: {', '.join(sorted(of)) or 'none'}."]
    return lines


def live(items: list[dict], model: str) -> list[str]:
    """The questions asked once more with the check on, as a user would meet it."""
    with ThreadPoolExecutor(ANSWERING) as pool:
        rows = list(pool.map(lambda i: answered(i, model), items))
    rows = [r for r in rows if r["checks"]]
    first = [r["checks"][0] for r in rows]
    return [
        "",
        f"## Whole turns with the check on ({model})",
        "",
        f"{len(rows)} answers checked: {first.count('supported')} supported, "
        f"{first.count('unchecked')} unchecked, {first.count('unsupported')} rewritten "
        f"({', '.join(r['id'] for r in rows if r['checks'][0] == 'unsupported')}), "
        f"{sum(r['withheld'] for r in rows)} withheld in the end. A turn took "
        f"{statistics.median(r['seconds'] for r in rows):.1f} s (median) and cost "
        f"${statistics.mean(r['cost'] for r in rows):.5f} (mean).",
    ]


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--checker", action="append", help="a model; repeatable")
    ap.add_argument("--repeat", type=int, default=2, help="answers to each question")
    ap.add_argument("--fresh", action="store_true", help="answer the questions again")
    args = ap.parse_args(argv)
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        people = conn.execute(
            "SELECT first_name, last_name FROM mps ORDER BY id"
        ).fetchall()
    # a planted passage or an earlier turn is the main runner's to set up
    items = [
        i
        for i in json.loads(QUESTIONS.read_text())["items"]
        if "plant" not in i and "before" not in i
    ]
    embed.warmup_local()
    rows = answers(items, args.repeat, args.fresh)
    tested = cases(rows, people)
    good = sum(c["kind"] == "good" for c in tested)
    turn_cost = statistics.mean(r["cost"] for r in rows if r["results"])
    turn_time = statistics.median(r["seconds"] for r in rows if r["results"])
    lines = [
        "# Source-support check",
        "",
        f"Generated {datetime.now():%Y-%m-%d %H:%M} by `uv run python -m "
        f"evaluation.support` with prompts {prompts.VERSION}. Regenerate; do not edit.",
        "",
        f"{good} different good answers by {CHAT_MODEL} to the evaluation questions, "
        f"and {len(tested) - good} copies spoiled by code. An answer itself took "
        f"{turn_time:.1f} s (median) and ${turn_cost:.5f} (mean).",
    ]
    models = args.checker or [support.SUPPORT_MODEL]
    for model in models:
        with ThreadPoolExecutor(CHECKING) as pool:
            results = list(pool.map(lambda c, m=model: judged(m, c), tested))
        lines += section(model, results)
        print("\n".join(section(model, results)), flush=True)
        for r in results:
            if r["kind"] == "good" and r["why"]:
                print(r["id"], r["why"], flush=True)
    lines += live(items, models[0])
    print("\n".join(lines[-2:]))
    REPORT.write_text("\n".join(lines) + "\n", "utf-8")
    print(f"written {REPORT}")


if __name__ == "__main__":
    main()
