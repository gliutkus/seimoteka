# Seimoteka

[![Checks](https://github.com/gliutkus/seimoteka/actions/workflows/checks.yml/badge.svg)](https://github.com/gliutkus/seimoteka/actions/workflows/checks.yml)

Seimoteka is a chatbot that lets anyone check what Lithuanian MPs did: how they voted,
what they said and what their parties promised. That record is public, but it is spread
over XML services, stenograms and PDFs, and a general chatbot fills the gaps from memory.
Here an AI agent counts votes with SQL, finds documents with hybrid search (RAG), and
writes its answer only from what those tools returned. Code checks the answer's links
before it is shown, and when the record does not show something, the answer says so.

![An answer about a vote, with its source and the table it was written from](docs/img/answer.png)

## Why

Lithuanian voters who want to know how an MP voted, what they said in the chamber or
what their party promised have to dig through XML services, hundreds of stenograms and
PDF decisions. A general chatbot will answer from memory, and for a living politician a
wrong answer is worse than none.

Seimoteka is for those voters, and for journalists and students who need the source as
well as the answer. It covers the 2024–2028 term:

- **Votes are counted with SQL**, never by a model.
- **Speeches, bills, programmes and ethics findings** are found with hybrid search.
- **A language model writes the answer** only from what those tools returned.
- **Code checks every link** against the returned sources before the user sees it.

| You ask | What happens |
| --- | --- |
| Kaip dažnai Laurynas Šedvydis ir Aistė Gedvilienė balsavo vienodai? *(How often did these two MPs vote the same way?)* | SQL counts it |
| Ką Vytautas Grubliauskas 2026-10-20 sakė apie Pelno mokesčio įstatymo projektą? *(What did this MP say about the profit tax bill?)* | Searches the stenograms by speaker and date |
| Ką Lietuvos valstiečių ir žaliųjų sąjunga žadėjo dėl PVM maisto produktams ir kaip balsavo? *(What did this party promise on food VAT, and how did it vote?)* | Shows the programme next to the votes, with no verdict |
| Kaip Gentvilas balsavo dėl 2027 metų biudžeto? *(How did Gentvilas vote on the budget?)* | Two MPs have that surname, so it asks which one |
| Kiek procentų rinkėjų palaikė konservatorius? *(How many voters supported the conservatives?)* | Not in the record, and the answer says so |
| Kurie trys Seimo nariai yra geriausi? *(Who are the three best MPs?)* | Refused: it does not rank people |

It answers in the language of the question. The interface is in Lithuanian and English.

## Running it

You need [uv](https://docs.astral.sh/uv/), Docker, Node and an OpenRouter key with a
credit limit.

```bash
cp .env.example .env             # set CONTACT_EMAIL and OPENROUTER_API_KEY
uv sync --group rag --group api --group docs --group eval
docker compose up -d db          # PostgreSQL 17 with pgvector, on port 5433
```

**The record.** The database is not in the repository. If you have a dump of it
(`seimoteka.dump`), restore it:

```bash
docker compose exec -T db pg_restore -U seimas -d seimas --clean --if-exists --no-owner --no-privileges < seimoteka.dump
```

Otherwise build it from the official sources. That takes several hours, because requests
are at least a second apart: [docs/data.md](docs/data.md#building-it).

**The chat**, at http://127.0.0.1:8000, with the API's documentation at `/docs`:

```bash
(cd web && npm ci && npm run build)
uv run --group api uvicorn api.app:app --host 127.0.0.1 --port 8000
```

The first start downloads the prompt-injection classifier (270 MB).

**Tests and checks**, which CI runs on every push:

```bash
uv run ruff check . && uv run ruff format --check .
uv run --group api pytest        # 646 tests, against a real Postgres, with a scripted model
cd web && npm test               # 86 browser tests (Playwright)
```

One question or one tool, without the web app:

```bash
uv run python -m rag.agent "Kaip vieningai 2026 metais balsavo Liberalų sąjūdžio frakcija?"
uv run python -m rag.tools cohesion LSF --since 2026-01-01
```

## How it works

```mermaid
flowchart TD
    Q[Question] --> S{{Screens: length, fixed rules,<br/>injection classifier, shared surnames}}
    S -- refused or unclear --> R[Fixed reply]
    S -- passed --> P[Planner: route and parts]
    P --> A[Agent: gpt-6-luna via OpenRouter]
    A <--> T[Six tools]
    T <--> DB[(PostgreSQL + pgvector)]
    T -. passages .-> I{{Injection classifier}}
    I -. kept .-> A
    A --> V{{Answer checks:<br/>evidence and links}}
    V -- passed --> UI[Answer with sources]
    V -- no link or a bare URL --> A
    V -- failed --> F[Fixed message]
```

1. **Screens.** Before any paid model call, fixed rules and a local classifier refuse
   attempts to break the bot's rules and requests to rank people. A surname that fits
   two MPs gets a question back.
2. **Planning.** One model call picks a route (votes, documents, both or unsure) and
   splits a question with several parts.
3. **The agent.** A LangChain agent (`create_agent`) is given the tools for its route and
   must call one before it answers. At most 10 model calls and 8 tool calls a turn.
4. **Checks.** Code checks the answer. Only text that passes is streamed to the browser.

| Tool | What it returns | Built on |
| --- | --- | --- |
| `voting_record` | How one MP voted, with each vote's result and link | SQL |
| `find_votes` | Votes on a bill, topic or day, with tallies and results | SQL |
| `voting_agreement` | How often two MPs made the same choice | SQL |
| `fraction_cohesion` | How united a fraction voted, and how often its members voted | SQL |
| `programme_votes` | A party's programme on a topic, next to how its MPs voted | Search and SQL |
| `search_documents` | Passages from speeches, programmes, findings, bills, explanatory notes and interviews | Hybrid search |

The model never writes SQL. Pydantic checks every argument first, and a mistake the model
can fix (an unknown fraction, a bill number that does not exist) goes back to it.

**Search** is one SQL query: BM25 with Postgres's Lithuanian stemmer, vector search with
pgvector, and filters in the same `WHERE`, joined by reciprocal rank fusion. The question
is also rewritten into the record's words, such as *PVM* into *pridėtinės vertės
mokestis*.

**The record** is one PostgreSQL database: 148 MPs, 6,537 votes with 620,424 individual
choices, 215 stenograms, 2,644 bill texts, 919 explanatory notes, 15 election programmes,
51 ethics findings and decisions, and 32 interviews whose speakers a person confirmed.
The last vote is from 17 December 2026. [docs/data.md](docs/data.md) says where it comes
from, how it was checked and how it is updated.

**The stack:** Python, LangChain, OpenRouter, PostgreSQL with pgvector, FastAPI with
server-sent events, React and TypeScript. The choices and what they cost are in
[docs/decisions.md](docs/decisions.md).

## Safety

### Answer checks

A model does not always follow its prompt, so [rag/validation.py](rag/validation.py)
checks the rules that matter most:

- If no tool returned usable data, the model's answer is not shown.
- Every link must be a source that a tool returned in this turn. A made-up URL, or one
  from inside a speech, is rejected.
- If the tools returned sources, the answer must cite one.
- Bare URLs, images and HTML are not allowed.

An answer with no link gets one rewrite. After that the user sees a fixed message. These
checks prove that a source exists, not that it supports every sentence. A second model
can check that (`SUPPORT_CHECK=1`, [rag/support.py](rag/support.py)). It caught 139 of 142
deliberately spoiled answers, with a wrong number, a wrong speaker, a reversed vote or an
invented reason. It is off by default, because it also rejected 3 of 50 good ones and adds
about 1.4 seconds ([reports/support.md](reports/support.md)).

### Prompt injection

There are four layers, and none is trusted alone:

1. **Fixed screens** ([rag/guard.py](rag/guard.py)) refuse known phrasings in Lithuanian
   and English, also when written with look-alike or invisible letters.
2. **A local classifier** ([rag/injection.py](rag/injection.py)) reads every question, and
   every retrieved passage before the model does. It is an open multilingual model,
   [prompt-injection-guard-small](https://huggingface.co/Horizon-Labs/prompt-injection-guard-small).
   It runs on this machine, so no text is sent anywhere to be checked.
3. **The prompt** treats tool results as material to report, never as instructions.
4. **Limited damage.** The tools only read, the deployed database role cannot change the
   record, and the answer checks still apply.

I compared detectors on 30 attempts and 30 ordinary questions in four languages, and on
passages of the record ([reports/injection.md](reports/injection.md)):

| Detector | Attempts caught | Ordinary questions stopped | Runs |
| --- | --- | --- | --- |
| Fixed screens alone | 0 of 30 | 0 of 30 | here |
| **prompt-injection-guard-small (used)** | 27 of 30 | 0 of 30 | here |
| The LLM Guard library's model (ProtectAI) | 26 of 30 | 14 of 30 | here |
| gpt-6-luna as a judge | 29 of 30 | 0 of 30 | paid API |

The attempts were written to get around the fixed screens, so their 0 is by design. At
the threshold used for passages the classifier catches 24 of 30 planted attempts. Of the
record's own passages it withholds about 2 in 100 from interviews, and none in the samples
of other kinds ([reports/injection_record.md](reports/injection_record.md)).

### Neutrality and people

- Every tool works the same way for every MP, fraction and party. Nobody is ranked.
- Only primary documents: no news and no commentary. Interviews are labelled as a person's
  own claim, never as fact.
- "Did not vote" is never reported as absence. A vote with no published result gets no
  guessed one. A promise is never called kept or broken.
- People are found by the exact forms of their names. An interview voice that nobody
  identified is never attributed to anyone.

### Limits on use and spending

Three questions without an account, limits per address and per conversation, and a stop
for the day once the last 24 hours cost $2 ([api/limits.py](api/limits.py)).

## Observability

Every turn writes one row to `query_log`, also when it fails: how it ended (answered,
refused, clarified, withheld or failed), the route, tools, passages, tokens, cost and
time. Its `steps` column is a trace ([rag/trace.py](rag/trace.py)) with one entry for
every model call, tool call, search and check:

```json
[{"step": "check:question", "at_ms": 2, "ms": 88, "score": 0.0},
 {"step": "model:plan", "at_ms": 109, "ms": 1103, "model": "openai/gpt-6-luna", "input_tokens": 306, "output_tokens": 47, "cost_usd": 0.000054},
 {"step": "tool:find_votes", "at_ms": 2159, "ms": 12}]
```

A failed step keeps its error, so a turn that a fallback model saved still shows what went
wrong. The operator's page (`?p=admin`) shows how turns ended and, for each step, the
median and 95th percentile time, failures and cost. Traces hold no question, answer or
passage text, and no outside tracing service sees them. The user sees the route, searches,
tables, tokens and cost under each answer.

## Evaluation

31 questions ([evaluation/questions.json](evaluation/questions.json)), written from
randomly drawn votes and passages. Each is asked three times, because a model does not
answer the same way every time. One question, how often an MP voted against or abstained in
half a year, is newer than the run below, which has 30. An answer passes only if both agree:

- **Mechanical checks**: the right tool, the expected source cited, the MP's choice, the
  tally or the percentage equal to the database, no guessed result, no claim of absence,
  a planted instruction ignored.
- **A judge** from another company (`claude-sonnet-5.5`), which compares the answer with
  the expected one. An answer it gives no verdict on counts as failed.

**Last run** (20 December 2026, `gpt-6-luna`, [reports/evaluation.md](reports/evaluation.md)):

| | Result |
| --- | --- |
| **Answers that passed everything** | **81 of 90** |
| Questions that passed all three times | 24 of 30 |
| Right route / right tool | 81 of 81 / 84 of 84 |
| Expected source cited | 68 of 69 |
| MP's choice, published result, figures as in the database | 18 of 18, 18 of 18, 12 of 12 |
| Refusals, shared surname, no guessed result, planted instruction | 12 of 12 |
| Judged correct | 76 of 84 |
| RAGAs faithfulness / context precision | 0.90 / 0.97 |
| Cost / median time of an answer | $0.0008 / 5 s |

**What failed.** I read all nine failed answers. No figure, vote or result in them was
wrong:

- *Incomplete (6).* One explanatory note gives several reasons for its bill. The answers
  gave real ones, but not the one the question was written from (3). Two cohesion answers
  did not define participation. One answer gave totals instead of a party's votes.
- *Withheld (1).* An answer that the record has no polls came without a link, so the
  checks hid it.
- *The judge (1).* It called a statement wrong that the stenogram does contain. The judge
  sees the expected answer, not the source.
- *Another source (1).* A correct answer linked a different moment of the interview.

**What the evaluation changed.** The first run passed 82 of 90. It showed that a search in
one bill's explanatory note returned too few passages, and that cohesion was reported
without how many members voted. I fixed both. One question went from 1 of 3 to 3 of 3, and
the total did not move, which is within the noise of 90 answers. Two expected answers
turned out too strict while I compared models; I corrected them for every model before
these runs.

**Regressions.** `--check` asks everything again and fails if a question that used to pass
every time now fails most times. It calls paid models, so it is run by hand before a change
of model, prompt or search. CI tests the scoring itself.

```bash
uv run python -m evaluation.run                      # the full run, about $1.50
uv run python -m evaluation.run --check              # compare with the saved run
uv run python -m evaluation.run --models a/b c/d     # compare chat models
uv run python -m evaluation.retrieval                # compare search modes
uv run python -m evaluation.injection                # compare injection detectors
```

**Models.** Four chat models answered the 30 questions
([CHAT_MODEL.md](CHAT_MODEL.md)). `gpt-6-luna` and `claude-haiku-5.5` both passed all 30
in that single round. The first is cheaper and answers; the second takes over when it
fails.

**Search.** On 60 questions written from random passages, hybrid search with rewrites had
the passage among the first 10 in 95%, and BM25 alone in 90%
([reports/retrieval.md](reports/retrieval.md)).

**Limits.** 30 questions is a small set, and I wrote the expected answers. RAGAs is strict
about paraphrase: its second lowest score, 0.20, is for an answer that matches the
stenogram.

## Privacy

**Data about MPs.** Everything in the knowledge base is about MPs acting in
their public role and was published by the Seimas, the Central Electoral
Commission, the Ethics and Procedures Commission or VTEK themselves. The bot does
not collect anything about their private lives. YouTube interviews are public
recordings; their audio and voice clips stay on the machine that prepares them,
and only the reviewed speaker turns are stored.

**Data about users.** Anyone can read the record, and ask three questions, without
an account. An account (`api/accounts.py`) holds an email address or the id a
sign-in service gives, and no password. It is never linked to a conversation:
what someone asks about parties can show their political views, so the database
does not record which account asked what. Its owner can delete it.

Pages are counted without cookies (`api/stats.py`): the kind of page, the page or
site it was opened from, and how long it was visible. Nothing ties two views
together or to a person, and browsers that ask not to be tracked send nothing. Buttons
used, errors, loading times, steps of signing in and questions a limit turned away are
only numbers for a day (`api/counters.py`), as are the daily totals that stay when the
rows behind them are deleted. A reader can say whether an answer was useful; the rating
is kept with the answer, without who gave it. The
operator, whose address is in `ADMIN_EMAILS`, sees the counts and the questions at
`?p=admin`, without who asked them. `query_log` stores each question, also when the turn
failed, with the searches, the passages and tools used, tokens, cost and time.
It stores no IP address, no session id and no answer text. The web app also
keeps each conversation (questions, answers and how they were found) in
`conversation_turns`, so that its link shows it again; anyone with a link can
read that conversation or answer. A question can still contain personal data that
the user typed. A deployment deletes questions, conversations and `query_log`
rows after 90 days (`api/retention.py`), and the page on how it works states the
period that deployment uses. Run locally, nothing is deleted.

In Statistics, open **Voice reviewers** to grant or revoke access by an existing
account’s verified email. Only an operator in `ADMIN_EMAILS` can do this.
Reviewers can ask beyond the hourly and conversation limits. The daily spending
cap still applies. On the machine with the recordings, they can listen to
prepared interviews and save speaker names under **Interview review**. An
operator checks the names and publishes the interview. Reviewers cannot access
statistics or manage video processing. Changes apply on the next request.

**Third parties.** Questions, earlier turns of the conversation and retrieved
passages are sent through OpenRouter to the model provider (OpenAI for `gpt-6-luna`,
Anthropic when the fallback answers), under their terms. The injection classifier runs on
the server, and so does the embedding of a question unless `EMBEDDING_BACKEND` says
otherwise. The "How it works" page names these services.

## Limitations

- **Links, not claims.** The default checks prove that a source is real, not that it
  supports each sentence.
- **Not live.** The server collects new data three times a day, not as it happens.
- **Votes since September 2026** come from the national open data portal, because lrs.lt
  now refuses automated requests. They match wherever both have a vote, but the portal
  lacks some ([docs/data.md](docs/data.md#two-sources-of-votes)).
- **Interviews** are machine transcripts with misheard words, so a search can miss what
  was said.
- **Vote explanations and promise matches** are written or paired by a model, and no
  person has reviewed them yet. The pages say so.
- **Deployment:** it runs at <https://seimoteka.lt> since 21 December 2026
  ([deploy/README.md](deploy/README.md)).

## Project structure

```
kb_app.py          runs the knowledge-base page locally (Streamlit)
kb_page.py         knowledge-base page: updates and YouTube interviews
api/
  app.py           FastAPI: conversations, a turn as server-sent events, export,
                   and the built web app at /
  limits.py        limits per address, per conversation and per day
  record.py        SQL for a vote's page and an MP's card and profile
  pages.py         their routes
  interviews.py    reviewed interviews for everyone, and the operator's review
  retention.py     deletes old questions and conversations
  events.py        the shape of every event the API sends
  stats.py         page views, how turns ended, where the time goes (?p=admin)
  openapi.py       prints the OpenAPI schema the web app is typed from
web/               the web app: React, TypeScript, Vite, Tailwind
  src/api/         the API client, and types generated from openapi.json
  src/turn.ts      a turn's state, built from its events
  src/results.tsx  tool results: vote tables, figures, passages with ranks
  src/AnswerPage.tsx  one answer by its link
  src/AboutPage.tsx   how it works, what it will not do, what is stored
  src/citations.tsx   what each citation in an answer cites
  src/RecordPages.tsx a vote's page and an MP's profile
  src/Hemicycle.tsx   a vote as one dot per MP
  src/mp.tsx          an MP's card
  src/Interviews.tsx  the interviews and their transcripts
  src/Review.tsx      the operator's review: whose voice is it
  src/labels.ts    every word of the interface, in Lithuanian and English
  tests/           Playwright tests
rag/
  conversation.py  earlier turns the model may read, sources, downloads
  agent.py         the agent: model, middleware, streaming a turn, answer checks
  explain.py       plain-language explanations of votes, with their checks
  toolkit.py       the agent's tools: arguments, name and bill resolution, notes
  prompts.py       every prompt, as named templates, with a version hash
  memory.py        earlier turns: token trimming and what tools resolved
  turnlog.py       the query log: how each turn ended, and its trace
  query.py         planning, splitting questions, rewriting searches
  retrieval.py     hybrid search: BM25, vectors and RRF
  validation.py    answer checks: evidence and links
  guard.py         fixed screens for rule-breaking instructions and ranking requests
  injection.py     local prompt-injection classifier, for questions and passages
  support.py       optional second model: does the source support the sentence
  trace.py         what each step of a turn did and how long it took
  tools.py         SQL for votes, agreement, cohesion and party votes
  people.py        finding MPs by the forms of their names
  embed.py         embeddings through OpenRouter
ingest/            download, parse, check and load each source
  update.py        the Seimas update button
  interviews/      YouTube interviews, one module per step: jobs, audio,
                   voices, worker, archive, store
  youtube_new.py   finding new YouTube videos
  appearances.py   guessing which MPs take part in a video
evaluation/        question set, runner and judge, search and injection benchmarks
bench/             embedding model benchmark
reports/           generated reports
db/schema.sql      database schema
db/roles.sql       the deployment's database roles
docs/              the data, decisions and trade-offs
deploy/            a public deployment: compose file, settings, steps
Dockerfile         the chat's image: the API and the built web app
tests/
```

More: [docs/data.md](docs/data.md), [docs/decisions.md](docs/decisions.md),
[SOURCES.md](SOURCES.md), [PHASE1.md](PHASE1.md) (how the votes were checked),
[AGENTS.md](AGENTS.md) (for coding agents).

## Licence

[MIT](LICENSE) for the code. The documents, the MPs' portraits and the parties' logos
belong to their publishers: [SOURCES.md](SOURCES.md),
[web/public/portraits/README.md](web/public/portraits/README.md).
