"""Write search questions from randomly sampled passages: evaluation/passages.json.

    uv run python -m evaluation.passages

The hand-written questions are too few to choose a search mode by: with 13 of them one
question moves a hit rate by 0.08. Here a model reads a passage of the record, picked by
a fixed seed and not by hand, and writes what a voter who never saw it might ask, in
everyday words. A question is kept only if a second call, shown the question and the
passage, says that the passage answers it and that the question names its subject.

Nobody reads these questions before they are used, so they compare search modes with one
another and say nothing about how good an answer is. Only passages that have an
embedding are sampled, so that no mode is measured on text it cannot see.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
from langchain.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from ingest.config import DATABASE_URL
from rag.query import structured

from .build import SEED
from .run import judge_model

PASSAGES = Path(__file__).with_name("passages.json")
WRITER = "anthropic/claude-haiku-5.5"
WANTED = {
    "stenogram": 20,
    "explanatory_note": 15,
    "bill": 15,
    "programme": 5,
    "youtube_interview": 5,
}
SPARE = 2  # passages read for each question wanted: some hold nothing to ask about
SAMPLE = """
    SELECT c.content, m.full_name, coalesce(c.source_url, d.source_url)
    FROM chunks c JOIN documents d ON d.id = c.document_id
    LEFT JOIN mps m ON m.id = c.speaker_mp_id
    WHERE c.doc_type = %(type)s AND c.embedding IS NOT NULL
      AND length(c.content) >= 500
      AND (c.speaker_mp_id IS NOT NULL
           OR c.doc_type NOT IN ('stenogram', 'youtube_interview'))
    ORDER BY md5(c.id::text || %(seed)s::text) LIMIT %(n)s
"""
WRITE = """You write test questions for a search engine over the Lithuanian \
parliamentary record. You are given one passage. Write one question in Lithuanian that \
a voter might ask, who has never seen the passage and does not know its wording, and \
that this passage answers.

- Use everyday words. Do not copy a phrase of the passage; where it uses an official \
term, use what people say instead.
- Name the subject (which law, policy or problem), so that the question makes sense on \
its own. Do not write "this passage", "the speaker" or a bill number.
- If a speaker is given, name that person in the question. Name nobody else: the \
passage gives others by an initial, and a guessed first name may be a wrong person's.
- If the passage is only procedure, greetings or boilerplate, set usable to false."""
CHECK = """You are given a question and one passage of the Lithuanian parliamentary \
record. Decide whether the passage answers the question, and whether the question is \
about a subject specific enough that a search could be expected to find this passage."""


class Question(BaseModel):
    usable: bool = Field(description="Whether the passage holds something to ask about")
    question: str = Field(description="The question in Lithuanian; empty if unusable")


class Fit(BaseModel):
    answers: bool = Field(description="The passage answers the question")
    specific: bool = Field(description="The question names a specific subject")


def written(model, doc_type: str, row: tuple) -> dict | None:
    content, speaker, source = row
    shown = f"SPEAKER: {speaker or '-'}\n\nPASSAGE\n{content}"
    made, _ = structured(
        model, Question, [SystemMessage(WRITE), HumanMessage(shown)], "json_schema"
    )
    if made is None or not made.usable or not made.question:
        return None
    fit, _ = structured(
        model,
        Fit,
        [
            SystemMessage(CHECK),
            HumanMessage(f"QUESTION\n{made.question}\n\nPASSAGE\n{content}"),
        ],
        "json_schema",
    )
    if fit is None or not (fit.answers and fit.specific):
        return None
    retrieval = {"types": [doc_type]} | ({"speaker": speaker} if speaker else {})
    return {
        "question": made.question,
        "passage": content,
        "sources": [source],
        "retrieval": retrieval,
    }


def main() -> None:
    model = judge_model(WRITER)
    items = []
    with psycopg.connect(DATABASE_URL) as conn, ThreadPoolExecutor(8) as pool:
        for doc_type, wanted in WANTED.items():
            rows = conn.execute(
                SAMPLE, {"type": doc_type, "seed": SEED, "n": wanted * SPARE}
            ).fetchall()
            made = pool.map(lambda row, t=doc_type: written(model, t, row), rows)
            kept = [item for item in made if item][:wanted]
            items += [
                {"id": f"{doc_type}-{n}", **item} for n, item in enumerate(kept, 1)
            ]
            print(f"{doc_type}: {len(kept)} of {wanted}")
    PASSAGES.write_text(
        json.dumps(
            {"seed": SEED, "writer": WRITER, "items": items},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        "utf-8",
    )
    print(f"written {PASSAGES}: {len(items)}")


if __name__ == "__main__":
    main()
