"""Compare complete chat turns using the same fixed Lithuanian questions.

Run with a capped OpenRouter key, e.g.
    python -m evaluation.compare openai/gpt-6-luna anthropic/claude-haiku-5.5

Models share the local embedder. Questions are serial within each model.
The adversarial passage patches a module globally and must run alone.
"""

import argparse
import json
import statistics
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg

from evaluation import run
from ingest.config import DATABASE_URL, OPENROUTER_API_KEY
from rag import agent, embed, prompts


def summary(rows):
    timings = [r["seconds"] for r in rows if r["usage"].get("model_calls")]
    return {
        "questions": len(rows),
        "passed": sum(
            bool(r["scores"]) and all(r["scores"].values()) and not r["error"]
            for r in rows
        ),
        "errors": sum(bool(r["error"]) for r in rows),
        "reported_usd": round(sum(r["usage"].get("cost_usd", 0) for r in rows), 8),
        "median_model_turn_seconds": statistics.median(timings) if timings else None,
    }


def save(folder, model, rows):
    # Omit retrieved texts and exception contents from shareable reports.
    results = [
        {
            **{k: row[k] for k in ("id", "scores", "seconds", "usage", "answer")},
            "error": row["error"].split(":", 1)[0] if row["error"] else None,
        }
        for row in rows
    ]
    report = dict(
        model=model, prompts=prompts.VERSION, summary=summary(rows), results=results
    )
    path = folder / (model.replace("/", "--") + ".json")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(model, report["summary"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="+")
    parser.add_argument("--out", type=Path, default=Path("reports/comparison"))
    parser.add_argument("--only", action="append")
    args = parser.parse_args()
    items = {i["id"]: i for i in json.loads(run.QUESTIONS.read_text())["items"]}
    chosen = [items[key] for key in args.only] if args.only else list(items.values())
    if not OPENROUTER_API_KEY or embed.key_limit(OPENROUTER_API_KEY) is None:
        parser.error("Set an OpenRouter key with a credit limit.")
    args.out.mkdir(parents=True, exist_ok=True)
    embed.warmup_local()
    models = {name: agent.build_model(name) for name in args.models}

    def evaluate(name):
        rows = []
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            for item in chosen:
                if "plant" in item:
                    continue
                row = run.ask(conn, item, model=models[name])
                rows.append(row)
                if (row["error"] or "").startswith("NotFoundResponseError:"):
                    break
        return rows

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = dict(zip(models, pool.map(evaluate, models), strict=True))
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        for name, rows in results.items():
            if len(rows) == sum("plant" not in item for item in chosen):
                rows.extend(
                    run.ask(conn, i, model=models[name]) for i in chosen if "plant" in i
                )
            save(args.out, name, rows)


if __name__ == "__main__":
    main()
