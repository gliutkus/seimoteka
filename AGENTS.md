# AGENTS.md

Instructions for coding agents (and people) working in this repository. Read the
[README](README.md) first for what the project is.

## Rules that do not bend

- **Neutrality.** Every tool works the same way for every MP, fraction and party. No
  hardcoded lists of politicians, no ranking, no special cases for a person.
- **No claim without a retrieved source.** The chat may not state facts about a person
  from the model's memory. "The record does not show it" is a correct answer.
- **Primary documents only.** Votes, stenograms, bills and their explanatory notes,
  programmes, ethics findings, VTEK decisions, and interviews whose speakers a person
  confirmed or the voice rule named (ADR 0001). No news, no commentary.
- **Not voting is not absence.** An empty choice means the member cast no vote. In an
  alternative vote, *Už* and *Prieš* mean motion A and motion B. Never work out a result
  the vote page does not state.
- **Be polite to the sources.** Everything goes through `ingest/http.py`: cached, at least
  a second apart, with a contact address. Never bypass the cache in a loop, lower the
  delay, fetch in parallel, or work around a refusal.

## Working here

- Python through **uv** only: `uv sync`, `uv run`, `uv add --group <group>`. No pip and no
  manual virtualenv. `uv.lock` is committed.
- The database is Postgres with pgvector: `docker compose up -d db`, port 5433. One
  database holds everything; do not add a vector store. Prefer SQL to Python for anything
  relational. `db/schema.sql` only adds what is missing, so it can be run again.
- Never commit `.env`, and never print it or source it in a shell.
- Fetch a real response before writing a parser for it.
- Find people by the forms of their names (`rag/people.py`), never by full-text search: the
  stemmer makes the surname *Balsys* and the verb *balsuoti* the same word.

## Before a commit

```bash
uv run ruff check . && uv run ruff format --check .
uv run --group api pytest
cd web && npm run build && npm test
```

- After changing the API's models:
  `uv run --group api python -m api.openapi > web/openapi.json && (cd web && npm run types)`.
- After changing a model, a prompt, a tool or search:
  `uv run python -m evaluation.run --check`. It calls paid models (about $1.50), so ask
  first. Files in `reports/` are generated: run the command named at the top of each, do
  not edit them.
- Small commits, with a short subject in plain English.

## Where things are

| To change | Look at |
| --- | --- |
| What a turn does, in order | `rag/agent.py` (`turn`) |
| A tool the model can call | `rag/toolkit.py`; its SQL in `rag/tools.py` |
| A prompt | `rag/prompts.py` |
| What is refused, and what is shown | `rag/guard.py`, `rag/injection.py`, `rag/validation.py` |
| What is recorded about a turn | `rag/trace.py`, `rag/turnlog.py`, `api/stats.py` |
| What is only counted by day | `api/counters.py`; the names a page may send in `api/stats.py` (`HAPPENINGS`) |
| Words of the interface | `web/src/labels.ts`, in Lithuanian and English |
| Evaluation questions | `evaluation/manual.json` (by hand) and `evaluation/build.py` (drawn from the database), which writes `questions.json` |
