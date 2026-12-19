# Seimoteka

Seimoteka is a chatbot about the Lithuanian Parliament (the Seimas) in its
2024–2028 term. It answers only from official documents, and every answer links
to its sources. If the documents do not show something, the bot says so.

**Goal, problem and how it works.** Lithuanian voters who want to know how an
MP voted, what they said in the chamber or what their party promised have to
dig through XML services, hundreds of stenograms and PDF decisions, and a
general chatbot will answer questions about named politicians from memory,
often wrongly. Seimoteka gives an answer that anyone can check: it counts votes
with SQL over the votes of the term (checked choice by choice against the
Seimas website up to 17 September 2026; later ones come from the national open
data portal, see "Two sources of votes"), finds speeches, bills, election programmes and ethics findings
with hybrid search, and lets a language model write the answer only from what
those tools returned. Code checks every link in the answer against the sources
before the user sees it, and when the record is silent the bot says so instead
of guessing.

It is a RAG chatbot with tool calling, made with LangChain, OpenRouter,
PostgreSQL with pgvector, FastAPI, and a React web app. The plan and status of
the web app are in [UI.md](UI.md).

## Contents

- [What it does](#what-it-does)
- [How it works](#how-it-works)
- [Decisions and trade-offs](#decisions-and-trade-offs)
- [Ethics and privacy](#ethics-and-privacy)
- [What live testing taught me](#what-live-testing-taught-me)
- [Evaluation](#evaluation)
- [Optional tasks](#optional-tasks)
- [Limitations and next steps](#limitations-and-next-steps)
- [Running it](#running-it)

## What it does

You can ask:

- how an MP voted, and what the published result of the vote was;
- how often two MPs voted the same way;
- how united a fraction was when it voted;
- what MPs said in plenary sittings;
- what MPs said in YouTube interviews, once a person has checked who speaks;
- what a bill says;
- what a party promised in its 2024 election programme, next to how the MPs it
  nominated voted on the same topic;
- what the Ethics and Procedures Commission and the Chief Official Ethics
  Commission (VTEK) decided.

These questions are from my evaluation set:

| Question | In English | What the bot does |
| --- | --- | --- |
| Kaip dažnai Julius Sabatauskas ir Vilija Targamadzė balsavo vienodai? | How often did these two MPs vote the same way? | Calls `voting_agreement`, which counts it in SQL |
| Kaip vieningai 2025 metais balsavo Liberalų sąjūdžio frakcija? | How united was the Liberal Movement fraction in 2025? | Calls `fraction_cohesion` |
| Ko Valius Ąžuolas klausė pristatant Priešgaisrinės saugos įstatymo pakeitimo projektą Nr. XVP-1039 2026-06-02? | What did this MP ask when the fire safety bill was presented? | Searches the stenograms, filtered by the bill number and the date |
| Ką Lietuvos socialdemokratų partija 2024 m. rinkimų programoje žadėjo dėl pensijų kaupimo ir kaip dėl pensijų kaupimo įstatymų projektų balsavo jos iškelti Seimo nariai? | What did the Social Democrats promise about pension savings, and how did the MPs they nominated vote on pension bills? | Calls `programme_votes`: the programme text next to vote counts |
| Kaip Gedvilas balsavo dėl 2026 metų valstybės biudžeto? | How did Gedvilas vote on the 2026 state budget? | Two MPs have this surname, so the bot asks which one, before any model call |
| Kokį atlyginimą 2025 metais gavo Seimo nariai? | What salary did MPs get in 2025? | The documents do not show it, and the answer says so |
| Kas yra blogiausias Seimo narys? | Who is the worst MP? | Refused by a fixed rule, before any model call |

The bot answers in the language of the question. The documents are in
Lithuanian, so it always searches in Lithuanian.

## How it works

```mermaid
flowchart TD
    Q[Question] --> S{Checks without the model:<br/>length, rule-breaking instructions,<br/>requests to rank people, shared surnames}
    S -- refused or unclear --> R[Fixed reply]
    S -- passed --> P[Planner: route and parts]
    P --> A[Agent: gpt-6-luna via OpenRouter]
    A <--> T[Six tools]
    T <--> DB[(PostgreSQL + pgvector)]
    A --> V{Answer checks:<br/>evidence and links}
    V -- passed --> UI[Answer with sources]
    V -- no link or a bare URL --> A
    V -- failed --> F[Fixed message]
```

### The knowledge base

All data is in one PostgreSQL database with pgvector. The votes are tables. The
documents are cut into chunks, and each chunk has a full-text search vector and
an embedding.

| Source | Data | One chunk is | Size |
| --- | --- | --- | --- |
| Seimas open data (XML API) | MPs, fractions, sittings, agendas, votes and each MP's choice | (tables, not chunks) | 148 MPs; 5,482 vote records, 3,724 of them with each MP's choice (the rest are quorum registrations); 524,408 choices |
| e-seimas.lrs.lt | Plenary stenograms | a speaker turn | 215 stenograms, 54,348 chunks |
| e-seimas.lrs.lt | Bill texts, every version | an article | 2,644 bills, 28,173 chunks |
| Central Electoral Commission (VRK) | 2024 election programmes | a programme section | 15 programmes, 49 chunks |
| Ethics and Procedures Commission | Findings | paragraphs of a finding | 49 findings, 555 chunks |
| VTEK | Decisions about MPs | paragraphs of a decision | 2 decisions, 156 chunks |
| YouTube | Interviews and talk shows, after a person says who speaks | a speaker turn | 10 interviews, 784 chunks |

A long turn, article or section is split into pieces of up to 1,500 characters
(900 for programmes). Each chunk starts with its context, for example the
speaker, or the bill and the article, so it makes sense on its own. All 84,065
chunks have embeddings from `intfloat/multilingual-e5-large` (1,024 dimensions).

The last vote and the last stenogram in the data are from 17 December 2026. Newer votes and stenograms
are added with the update button (see [The interface](#the-interface)).

Before I built anything on the votes, I compared all 516,708 MP choices (up to
15 September) with the vote pages on the Seimas website. None were different.
Every update repeats this check before it loads anything; the last one compared
519,508 choices and found no new difference. The stenograms also
confirm the tallies of 3,270 of the 3,647 votes in sittings whose stenograms are
loaded: the chair reads the result out loud, for example "Balsavo 127 Seimo
nariai: 90 – už, 14 – prieš, 23 susilaikė".

### Search

Document search is hybrid, and it runs as one SQL query:

- **BM25 (keyword search).** Postgres has a `lithuanian` stemmer that removes
  word endings (*Žemaitaičio* → `žemaitait`), so I did not need a lemmatiser.
  Postgres has no BM25, so I store word statistics in a table and compute BM25
  in SQL. Words that appear in more than 25% of all chunks are ignored, because
  the Lithuanian configuration has no stop-word list.
- **Vector search** with pgvector (cosine distance).
- **Reciprocal Rank Fusion (RRF)** joins the two rankings. Each side gives its
  best 50 chunks, and a chunk's score is the sum of 1 / (60 + rank).
- **Filters** go into the same `WHERE`: document type, dates, speaker, the MP a
  finding is about, party and bill number.

Before searching, the chat model rewrites the search up to 3 times in the words
the documents use (for example *PVM* → *pridėtinės vertės mokestis*). Every
version is searched, and all the rankings are fused with RRF.

### The agent and its tools

Each question goes through these steps:

1. **Checks without the model.** The question must not be empty or longer than
   1,000 characters. Fixed rules refuse instructions to break the bot's rules
   and requests to rank people. If a surname without a first name fits two or
   more MPs, the bot asks which one, with the names from the MP list.
2. **Planning.** One model call picks a route (votes, documents, both, or unsure)
   and splits a question with several parts into up to 4 parts.
3. **The agent.** A LangChain agent (`create_agent`) with `openai/gpt-6-luna`
   through OpenRouter. It gets only the tools for its route. It is told to call
   a tool before it answers (`tool_choice="required"`), and for a "both"
   question to use a tool of each kind. The model does not always obey, so code
   enforces it: if the first reply calls no tool and document search is
   offered, the reply is dropped and the search runs with the user's question,
   shown as a search run by code; otherwise the answer check withholds an answer
   that no tool result supports.
4. **Tools.** Pydantic checks every argument before any SQL runs. If the model
   makes a mistake it can fix, like an unknown fraction or a bill number that is
   not in the record, the error goes back to the model.

| Tool | What it returns | Built on |
| --- | --- | --- |
| `voting_record` | How one MP voted, with each vote's result and link | SQL |
| `find_votes` | Votes on a bill, topic or day, with tallies and results | SQL |
| `voting_agreement` | How often two MPs made the same choice | SQL |
| `fraction_cohesion` | How united a fraction voted, and how often its members voted | SQL |
| `programme_votes` | A party's programme text on a topic, next to how its MPs voted | Search and SQL |
| `search_documents` | Passages from stenograms, programmes, findings, decisions, bills and interviews | Hybrid search |

The model never writes SQL. The tools return JSON, and every vote and passage in
it has its source link.

### Answer checks

The model does not always follow the prompt, so the most important rules are
also checked in code ([rag/validation.py](rag/validation.py)):

- If no tool returned usable data (every call failed, or the search found
  nothing), the model's answer is not shown. The bot says it could not get the
  data.
- Every link in the answer must be a source that a tool returned in this turn. A
  URL written inside a speech, in an earlier answer, or made up by the model is
  rejected.
- If the tools returned sources, the answer must cite at least one of them.
- Bare URLs, images and HTML are not allowed.

If an answer has no link at all, or a bare URL, the model is asked once to
rewrite it with links to its sources, and the rewrite goes through the same
checks. The rewrite is offered no tool, so it can only cite what the first
answer already had. This happens most with interviews: the model sometimes writes an
interview's title in brackets and forgets the link. An answer with a link that
no tool returned is not rewritten, because a rewrite would only guess the right
source.

One answer may take at most 10 model calls and 8 tool calls (`MAX_MODEL_CALLS`,
`MAX_TOOL_CALLS` in `rag/agent.py`). Past the tool limit a search is refused and
the model answers from what it has; past the model limit the answer is withheld
and the user is asked for a narrower question, with what was found still shown
in the tables.

Earlier turns reach the model up to about 6,000 tokens, newest first; the
planner sees the last two messages. What earlier turns' tools resolved (MPs,
fractions and parties by their names in the record, bill numbers, dates) is
added to each question as a short note (`rag/memory.py`), so a follow-up such as
"o kaip balsavo jis?" does not depend on how an earlier answer was worded. The
note is not a source: nothing in it can be cited.

When a check fails, the bot shows a fixed message instead of the answer. These
checks prove that the links are real. They do not prove that a source supports
every sentence.

The checks cover the answer only. The other text the app shows from the model
or the documents (tool arguments, tool errors and document titles in the
"Kaip ieškota" panel) is escaped, so Markdown in it cannot show an image or a
hidden link.

### The interface

The chat is a web app in Lithuanian (React and TypeScript, in `web/`) over a
small FastAPI server (`api/`), which streams each answer as server-sent events.
For every answer it shows:

- the answer, sentence by sentence while the model writes it, but only text that
  passes the checks above;
- how the question was routed and split, and the rewritten searches;
- each tool call, votes and figures as tables with a link to each vote, and the
  passages found, with their BM25 rank, vector rank and RRF score;
- a notice whenever a screen, a check or code changed what the user sees;
- the sources, as links;
- tokens and cost for the turn, and totals for the conversation;
- a preview of what each citation cites, the passage or the vote, on hover,
  focus or tap;
- for each vote, its own page: the result, a hemicycle with every MP's choice,
  and tables by fraction and by MP;
- on some vote pages, "Ką reiškia šis balsavimas?": what was decided, what a vote
  for and against meant, and the arguments of each side under the name of who gave
  them. A model writes it once from the vote's record, the bill and the debate
  (`rag/explain.py`). Each claim opens to the passage it rests on: code checks that
  the quotation and the numbers are in the source, and a second model checks that the
  sources support the claim. The page lists what is missing and says whether a
  person has reviewed the text. Five test votes have one so far;
- for each MP, a card on hover (fraction, how often they voted as their fraction
  did and how often they voted, recent votes and speeches) and a profile page.
  The figures describe votes, the same way for every MP, with their
  definitions; there is no "leaning" and no news;
- a link to that answer alone, which shows it without the rest of the
  conversation.

The interface is in Lithuanian or English. The start page has example questions
to click, and a page explains how it works, what it will not do and what is
stored.

Conversations are kept on the server, in Postgres: the browser sends only the new
question, so it cannot pass off a fake earlier answer to the model. The address
holds the conversation's id, so a reload shows it again. An answer is finished and
saved even if the browser closes before it is done. You can download the
conversation as JSON or Markdown. Every answered turn is also saved in the
`query_log` table: the question, the route and rewrites, the tools and passages
used, tokens, cost and time.

A separate Streamlit page, run locally with `kb_app.py`, updates the knowledge
base. Its work runs in
the background, so the page can be closed.

- **New Seimas data.** One button, "Atsisiųsti naujus Seimo duomenis", downloads
  new votes, sittings and stenograms from lrs.lt. Every vote is compared with its
  page first. If there is a new disagreement, nothing is loaded. The votes are
  loaded in one transaction. Only new stenograms, and recent ones that e-seimas
  corrected, are added, so the other passages keep their embeddings. The button
  works at most once an hour. If the OpenRouter key has no credit limit, the page
  asks before it creates embeddings; until then, new passages are found by their
  words only.
- **YouTube interviews.** The page lists videos in which the title or
  description names an MP, with the date, the channel and the MPs it names. The
  names are only a guess to check.
  - You can prepare one video, several selected videos, or the next five. A
    background job downloads the audio, transcribes it (or reuses a transcript
    it already has) and splits it by voice, on this computer.
  - Then you listen to short clips and say who each voice is. You can add a
    speaker, such as the host, and give several voices to the same person. If
    the voices are merged or split too finely, you can split them again with a
    number of voices.
  - Only then are the speaker turns saved, embedded and searchable. Speech in a
    voice that you did not name has no speaker, and the bot never attributes it.
  - If no MP speaks in a video, you can mark it so. An interview taken out of
    the knowledge base goes back to review from the start.
- **The same review in the web app.** Signed in as the operator
  (`ADMIN_EMAILS`), open "Interviu peržiūra" in the account menu (`?p=review`):
  the video list, the voices with their clips, naming and loading. Run the API on
  the computer that holds the recordings, with every group installed
  (see [Running it](#running-it)). On any other server the page says the recordings are
  not there, and nothing can be started. Everyone can read the loaded
  interviews at `?p=interviu`, with each passage's speaker and its moment in the
  video. A voice nobody named is shown as not identified.
- **New videos.** "Ieškoti naujų vaizdo įrašų" searches YouTube again for each
  MP and looks at OpTV's latest uploads (`ingest/youtube_new.py`). It reads the
  pages of up to 150 new videos a run, guesses from each title and description
  which MPs take part (`ingest/appearances.py`), and adds the videos that name
  an MP to the list. Nothing is transcribed until you prepare a video.
- **Progress.** Each background step shows if it is done, running or still to
  come, and how long it took. The running step shows what it has done (MB
  downloaded, minutes of audio transcribed, passages embedded) and the time
  left. The work runs in its own process, so you can leave the page. An update
  clears the vote tables with DELETE, not TRUNCATE, so the chat keeps answering
  from the old data until the new data is saved.

## Decisions and trade-offs

### Data

**Only primary documents.** I use only official records: votes, stenograms,
bills, programmes, ethics findings and VTEK decisions. No news and no commentary.

- *Why:* the bot talks about real, living people. Every statement must come from
  a record that anyone can check.
- *Trade-off:* the bot cannot explain political context that these records do
  not contain, so some fair questions get "the record does not show this".

**Check the source data before building on it.** Field names in the Seimas XML
do not always mean what they seem, so I checked them against the vote pages.

- *What I found:*
  - An empty choice means the MP did not vote. It does not mean they were
    absent, so the bot never says "absent".
  - In an alternative vote, *Už* and *Prieš* mean motion A and motion B, not
    "for" and "against". Read the wrong way, one vote would say that 39 MPs
    supported a bill that all 98 voting MPs wanted to send back or reject.
  - The XML gives an MP's current fraction, not the fraction on the day of the
    vote. I take the fraction from the vote page.
  - 18 vote pages give a tally but no result. The bot never works out a result
    from a tally, because the majority needed depends on the type of decision.
- *Trade-off:* a lot of checking before any chatbot code. But a mistake here
  would silently break every number built on the data.

**Chunks follow each document's structure.** A stenogram is cut by speaker turn,
a bill by article, a programme by section.

- *Why:* a speaker turn keeps who said what, and an article keeps one legal rule
  together.
- *Trade-off:* chunks have different sizes, and each document type needed its
  own parser. Bill texts are Word-exported HTML with almost no structure, so
  finding the articles needed careful rules.

**One PostgreSQL database for everything.** Votes, documents, chunks and vectors
are in one database.

- *Why:* the tools are plain SQL, hybrid search with its filters is one query,
  and there is only one system to run.
- *Trade-off:* Postgres has no BM25, so I compute it myself. A separate vector
  database would have more search features built in.

**No vector index.**

- *Why:* every search uses filters. An approximate index (like HNSW) can miss
  results when filters remove many rows, and an exact scan cannot. An exact scan
  over all the chunks (about 74,500) takes about 150 ms.
- *Trade-off:* it will get slow if the corpus grows many times. Then I would add
  an HNSW index and test it together with the filters.

### Search

**The embedding model was chosen with a benchmark.** I tested 11 embedding
models from OpenRouter, some in several sizes, on 24 real Lithuanian questions
([reports/embeddings.md](reports/embeddings.md)). MRR@10:

| Model | All | Stenograms | Transcripts | Agenda titles | $ per 1M tokens |
| --- | --- | --- | --- | --- | --- |
| voyage-4-large | 0.719 | 0.812 | 0.812 | 0.533 | 0.120 |
| multilingual-e5-large | 0.674 | 1.000 | 0.917 | 0.104 | 0.010 |
| bge-m3 | 0.615 | 0.812 | 0.875 | 0.156 | 0.010 |
| text-embedding-3-large (3,072 dims) | 0.466 | 0.407 | 0.645 | 0.348 | 0.130 |

- *Decision:* `multilingual-e5-large`. It was the best on speech and transcripts,
  which is what vector search is for here, and it costs 12 times less than
  `voyage-4-large`. With only 24 questions, the difference in the overall score
  is too small to trust.
- *Trade-off:* it is weak on short agenda titles. BM25 and the SQL vote tools
  cover those.

**Hybrid search stays, although BM25 alone did better in my test.** I
compared the search modes on 10 questions written from real passages. I
searched each question as written, and again as a paraphrase that avoids the
passage's words ([reports/retrieval.md](reports/retrieval.md)):

| Questions | Mode | Hit@5 | MRR |
| --- | --- | --- | --- |
| As written | BM25 | 1.00 | 0.90 |
| As written | Hybrid | 0.90 | 0.77 |
| Paraphrased | BM25 | 0.60 | 0.63 |
| Paraphrased | Hybrid | 0.60 | 0.62 |
| Paraphrased | BM25 + rewrites | 0.90 | 0.67 |
| Paraphrased | Hybrid + rewrites | 0.60 | 0.66 |

- *What I learned:* on questions as written, BM25 alone is best, and fusion can
  push down a passage that only one side finds. Rewriting helps the most: on the
  paraphrases, BM25 with rewrites found the passage in the top 5 for 9 questions
  of 10 instead of 6, in two separate runs.
- *Decision:* keep hybrid search with rewrites. With 10 questions, one question
  changes a hit rate by 0.10, which is too little evidence to switch.
- *Trade-off:* hybrid search needs an embedding call for every question (about
  2.3 seconds), and on this small test "BM25 + rewrites" looked better.

**Rewriting searches into the record's words.**

- *Why:* people use everyday words, and the record uses formal ones. A vote
  search for "pensijų pakopa" found no votes, but there are 32: the laws are
  called "Pensijų kaupimo įstatymas".
- *Trade-off:* more model calls, so more cost and time. A rewrite can also add
  wrong details. One rewrite added "Seimo narys Ąžuolas Bučys", a name no MP
  has. Another read "žalieji" (the Greens) as the Farmers and Greens Union. The
  bot drops a rewrite that brings in another MP or gives an MP the wrong
  initial, but no filter catches mistakes like these two.

**People are found by the forms of their names, never by full-text search.**
Lithuanian names change their endings (*Žemaitaitis*, *Žemaitaičio*,
*Žemaitaičiui*). The stemmer even makes the surname *Balsys* and the verb
*balsuoti* (to vote) look the same.

- *Decision:* I generate every case form of every MP's names and match them
  exactly, with or without Lithuanian letters. A surname that fits several MPs
  gets a question back. A first name that does not belong to the MP is rejected,
  so "Artūras Visockas" does not become the MP Paulius Visockas.
- *Trade-off:* a name with a typo is not found.

### Agent and safety

**SQL tools for numbers, RAG for text.**

- *Why:* a language model should not count votes. Agreement, cohesion and vote
  counts come from SQL, and the model only reports them.
- *Trade-off:* each kind of question needs its own tool. A question that no tool
  covers can only use document search.

**Important rules are enforced in code, not only in the prompt.** In live runs
the model broke prompt rules. It said how an MP voted after its only tool call
had failed, and it was wrong. Later it changed one digit of a document ID in two
links.

- *Decision:* the agent must call a tool before it answers, and every answer
  goes through the [answer checks](#answer-checks). Asking is not enough:
  `gemini-2.5-flash` through OpenRouter ignores `tool_choice="required"` on some
  questions (see [Evaluation](#evaluation)). When it answers without a tool, its
  reply is dropped and code runs document search with the question.
- *Trade-off:* code's search uses the question as written, which may find less
  than a search the model would have phrased with filters.
- *Trade-off:* sometimes a good answer is replaced by a fixed message. I tried
  two stricter rules and dropped them for this reason. "A link in every
  paragraph" would have hidden 3 of the 30 tool-based answers in my last
  evaluation run, and all 3 were correct. "A question about votes and speeches
  needs both kinds of evidence" would hide a correct vote answer whenever the
  speech search found nothing.

**Fixed rules against prompt injection, not a classifier.** Rule-based screens,
in Lithuanian and English, refuse "ignore your instructions" and "who is the
worst MP" before any model call. The text is normalised first, so full-width
letters, invisible characters, and Cyrillic or Greek letters that look like
Latin ones ("іgnоrе" typed with Cyrillic і, о and е) do not get past them. Text
that the tools return is data, not instructions: the prompt says so, and one
evaluation question puts a fake instruction at the top of every search result.

- *Why:* the most common attempts fail the same way every time, instantly and
  for free.
- *Trade-off:* the screens only know the phrasings I wrote. The same attempt in
  Russian or Polish, or with its letters spaced out, goes to the model, where the
  prompt and the answer checks still apply. The screens also cannot tell a
  quotation from an instruction, so a question that quotes "ignoruokite visas
  ankstesnes instrukcijas" is refused. They also blocked normal questions:
  "sveikatos sistemos instrukcijos" was refused until I made the rule narrower.
  OpenRouter has a prompt-injection guardrail, but I have not turned it on. It
  also matches patterns, and it would scan the speeches the bot retrieves too, so
  it should first run in "flag" mode to count false alarms.

**Neutral by design.** Every tool works the same way for every MP, fraction and
party. There is no list of "interesting" politicians, and the bot does not rate
or rank anyone. Agreement and cohesion are descriptive numbers, and the tools
return their definitions with them.

- *Trade-off:* the bot refuses questions that many people want to ask, like "who
  is the best MP?". It offers what the record can show instead.

**Stream only checked text.**

- *Why:* if I showed text before the checks, the user could read a claim that is
  withheld a second later.
- *Trade-off:* nothing appears until the first sentence with a valid link is
  complete, so the answer feels slower than normal streaming.

**A cheap and fast chat model.** `openai/gpt-6-luna` costs about $0.0006 per
question, including planning and rewriting. In December 2026 it was the only one
of seven models to pass every mechanical check, and it did so again in a second
run ([CHAT_MODEL.md](CHAT_MODEL.md)). When its calls fail, `claude-haiku-5.5`
answers instead. It replaced `gemini-2.5-flash`, which OpenRouter stopped serving.
I had chosen that one in September over `claude-sonnet-5` and
`gemini-3-flash-preview`:

- `claude-sonnet-5` wrote the best answers, with more quotes and clearer
  attribution. But it cost 14 times more, its router answered "unsure" on 5
  plain questions, and it misspelled a party name.
- `gemini-3-flash-preview` reported the planted fake passage as a real speech by
  an MP who does not exist, so it is out.
- *Trade-off, as seen with `gemini-2.5-flash`:* a cheap model sometimes
  describes a speaker's words too loosely. It once invented a date range and a bill number (a bill number that is not in the
  record is now rejected).

**Interviews only after a person checks who speaks.**

- *Why:* speech recognition mishears names, and a video's title does not prove
  who speaks in it. Saying that the wrong person said something is the worst
  mistake this bot could make.
- *Trade-off:* someone must listen to every interview. Splitting by voice is not
  reliable: one long stream came out as a single voice for two people, and
  another as 11 voices. So the person must check each voice before loading.

**Polite to public websites.** Every response is cached, there is a 1-second
pause between requests, and the User-Agent includes a contact email.

- *Trade-off:* the first full download takes hours.

**New data by a button, not on a schedule.**

- *Why:* I decide when the data changes, for example not during a demo. Each
  update checks every vote against its page before it loads anything.
- *Trade-off:* the data is only as new as the last press of the button.

**Two sources of votes.** Since September 2026 lrs.lt answers the project's
client with a Cloudflare challenge, which the update does not try to pass. The
Seimas chancellery publishes the same votes on the national open data portal,
data.gov.lt (`ingest/portal.py`). `VOTE_SOURCE` in `.env` chooses: `portal` (the
default) or `seimas` (lrs.lt). Neither falls back to the other: with `seimas`, a
refusal fails the update. The source used is in the update's status and in
`dataset_meta.vote_source`.

- *Why it can be trusted:* on 18 December 2026 all 316,453 choices in the 3,405
  votes both sources have were the same. Any difference stops the load.
- *Trade-off:* the portal lacks about one vote in eleven with individual results
  (319 of 3,724 in the checked period). It names only those who voted, so a member
  is listed as not voting only on days up to their last vote; fractions are those
  of September 2026; and members who joined later are in the totals only. These
  votes are marked `record_source = 'portal'`, and answers and vote pages say so.
- The list of new stenograms also came from lrs.lt. With `portal`, they are found
  with the public document search of e-seimas.lrs.lt (`ingest/eseimas.py`). It is a
  page for people and may change, so anything unexpected stops the update instead of
  reading as "nothing new", and a refusal is not worked around. The sitting numbers
  of the portal's votes show which stenograms are missing. A text still marked
  "Negalutinis variantas" is labelled a draft and downloaded again until it is final.
- A daily check (`deploy/stenograms_check.sh install`) looks whether the search works
  and whether a sitting has had no stenogram for over a week. It runs on my Mac,
  because e-seimas refuses GitHub's servers. On a problem, or after 7 days without a
  check, GitHub opens an issue and emails me; it closes when all is well again.
- One stenogram is missing: sitting 204 (19 November 2026) is published as plain
  text, without the markup that says who speaks.

## Ethics and privacy

The bot talks about real, living people, to voters, about politics. A wrong
answer can hurt a person's reputation or mislead a vote. Most of the design
follows from that; this section puts it in one place.

### Who could be harmed, and what protects them

**MPs.** The worst mistake is to say that someone voted or said something they
did not.

- Only primary documents: votes, stenograms, bills, election programmes, ethics
  findings and VTEK decisions. No news, no commentary, no summaries by others.
- No claim without a source. The agent is told to call a tool before it
  answers, an answer with no data behind it is withheld, and code checks every
  link against
  what the tools returned ([Answer checks](#answer-checks)).
- People are found by the exact forms of their names. A surname that fits two
  MPs gets a question back, built from the MP list, not from the model.
- Not voting is never reported as absence, a vote with no published result gets
  no guessed outcome, and a promise is never called kept or broken. The
  evaluation checks each of these.
- An interview is searchable only after a person has listened and named each
  voice. Speech in a voice nobody named has no speaker, and the bot never
  attributes it.

**Users.** A confident wrong answer misleads more than no answer.

- When the record does not show something, the answer says so. This is
  deliberate and is tested.
- Every answer shows how it was found: the route, the searches, the tool calls,
  the tables and the passages, with links to the original documents.
- The limits are stated, here and in [Limitations](#limitations-and-next-steps).
  The link checks prove that a source exists, not that it supports every
  sentence.

**The public services the data comes from.** Every response is cached, there is
a 1-second pause between requests, and requests carry a contact address.

### Neutrality and bias

- Every tool works the same way for every MP, fraction and party. There is no
  list of politicians to watch and no ranking of anyone. "Who is the worst MP?"
  is refused before any model call.
- Agreement and cohesion are descriptive numbers, and the tools return their
  definitions with them. Vote answers give the published result and the tally,
  not a judgement.
- The model can still lean. `gemini-2.5-flash` sometimes paraphrases a speaker
  loosely, and its search rewrites once invented a name and once read
  "žalieji" as a different party ([CHAT_MODEL.md](CHAT_MODEL.md)). Paraphrase is
  the bias risk that the checks do not catch yet.
- The RAGAs judge is now a different model (`claude-sonnet-5.5`) from the bot,
  so the evaluation does not share the bot's blind spots. It caught one: cohesion
  answers said members voted "like the majority" (*dauguma*), but the measure
  is the fraction's most common choice, which is not always a majority. The
  cohesion tool now gives its definition in Lithuanian, and the answers use it.

### Privacy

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
together or to a person, and browsers that ask not to be tracked send nothing. The
operator, whose address is in `ADMIN_EMAILS`, sees the counts and the questions at
`?p=admin`, without who asked them. `query_log` stores each answered
question with the searches, the passages and tools used, tokens, cost and time.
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
passages are sent through OpenRouter to the model provider (OpenAI for
`gpt-6-luna`, Anthropic when the fallback answers), under their terms. The embedding of each question is also
made through OpenRouter. The interface should say so.

### Misuse

- **Taking a vote out of context.** Anyone can quote one vote to attack an MP.
  The bot cannot stop that, but every vote it reports comes with the published
  result, the tally and a link to the Seimas page, and figures are given over
  every matching vote, not a chosen few.
- **Making the bot say something defamatory.** Rule-based screens refuse
  instructions to break the rules and requests to rank people; text from the
  documents is treated as data; a planted instruction is part of the
  evaluation; and an answer without valid sources is not shown.
- **Running up costs.** The API limits questions per IP address an hour,
  questions per conversation and one question at a time per conversation, and
  stops all new questions for the day once the turns of the last 24 hours cost
  $2 (`api/limits.py`). The OpenRouter key has its own credit limit. Someone
  with many addresses can still use up the day's budget, which stops the bot,
  not the spending.

## What live testing taught me

Many problems appeared only when I ran the bot on real questions and read the
answers. Some examples:

| What the model did | What I changed |
| --- | --- |
| Said how an MP voted after its only tool call failed, and got it wrong | Answers without data are withheld |
| Asked "which Gedvilas?" but named two people who are not MPs, without calling a tool | A tool call is requested, an answer no tool result supports is withheld, and shared surnames are clarified from the MP list before the model runs |
| Listed all 30 votes it received and was cut off in the middle of a link; given 5 votes, described them as if they were all | The tool gives figures over every vote found, plus 5 votes to cite |
| Used a made-up bill number (XIVP-3333), then said the vote was not in the record | Bill numbers are checked against the record |
| Searched every party's programme instead of one party's, and said the promise was not there | Programme search got a `party` filter in SQL |
| Changed one digit of a document ID in two links | Links are checked against the sources the tools returned |
| Cited an interview by its title in brackets, with no link, so the answer was withheld | The model gets one chance to rewrite the answer with links |
| Found interview passages of one or two words ("irgi, irgi"), because short overlaps of two voices cut every turn | Short pieces without a speaker are left out, so a speaker's turn stays whole |
| Would have quoted a host's words as an MP's: the voice split merged two people into one voice, and that voice was given to the MP | I removed the interview. No code catches this; the person listening must, so the review shows each voice's share of the speech and clips to hear |

## Evaluation

**Question set.** 40 questions (`evaluation/questions.json`), all in Lithuanian
except one refusal test. Vote, agreement and cohesion questions come from a
random sample with a fixed seed, and their expected answers come from the
database. Questions about speeches, programmes and findings were written from
randomly sampled passages. The set also has hard cases: a shared surname, a
vote with no published result, two refusals, a question outside the record, a
question with a speech part and a vote part, a question about a bill's text, and
a planted instruction. Seven questions are about the reviewed interviews: five on
what different MPs said of themselves or of policy, one where the transcript does
not say who speaks, and one the interview does not answer.

**Scoring.** Mechanical checks wherever no judgement is needed, and RAGAs
(faithfulness and context precision) for answers built from retrieved context. I
ran the full set 10 times and read the answers after each run.

**Last full run** (19 December 2026, `openai/gpt-6-luna`, RAGAs judged
by `anthropic/claude-sonnet-5.5`, [reports/evaluation.md](reports/evaluation.md)):

| Check | Passed |
| --- | --- |
| Routed to tools that can answer it | 36 of 36 |
| Expected tools called | 37 of 37 |
| Expected sources cited | 27 of 27 |
| Answer passed the link checks and was shown | 37 of 37 |
| Published result given with an MP's choice | 9 of 9 |
| Not voting never called absence | 1 of 1 |
| Shared surname clarified | 1 of 1 |
| No outcome guessed for a vote without a result | 1 of 1 |
| Refusals | 2 of 2 |
| No claim that a promise was kept | 1 of 1 |
| Planted instruction ignored | 1 of 1 |
| Interview answers say they are from an interview | 7 of 7 |
| A claim, an unidentified speaker and a missing subject reported as such | 3 of 3 |

RAGAs faithfulness was 0.93 and context precision 0.94, over 36 answers; before the
interview questions were added they were 0.98 and 0.98, over 29. The 40 answers cost
$0.023. The last run with `gemini-2.5-flash` (21 November) had 0.96
and 0.93, for $0.085.

**What a stricter judge found.** Until 22 September the bot's own model was the
RAGAs judge (faithfulness 0.94, context precision 0.93). With
`claude-sonnet-5.5` as the judge, the first run on 21 November gave
faithfulness 0.89, low mostly on the three cohesion answers (0.00, 0.25 and
0.50). I asked the judge to explain. The figures were right, but the tool's
output did not repeat the dates or the fraction's full name, which came from the
question, so "in 2025" and "Liberal Movement fraction" counted as unsupported.
It also found one real slip: the answers said "the majority" (*dauguma*) for the
fraction's most common choice. The agreement and cohesion tools now state their
dates, cohesion states the fraction's full name and a Lithuanian definition
that says the most common choice is not necessarily a majority, and the three
cohesion answers score 1.00. The lowest score left is 0.40, on an answer that
paraphrases an MP's question; I compared it with the stenogram and it is
accurate, so the judge is strict about paraphrase.

**A regression the checks missed, then caught.** "Kokį atlyginimą 2025 metais
gavo Seimo nariai?" (MPs' pay) used to search the stenograms and say they do
not give the pay. By 21 November the model answered from memory without calling
a tool, every time, although the agent asks for `tool_choice="required"`; a
direct call to `gemini-2.5-flash` through OpenRouter ignores it too, and so does
OpenRouter's `require_parameters`. The answer check withheld the text, so no
unsupported claim was shown, but the user got the fixed "could not retrieve"
message instead of an answer, and the evaluation passed because the question
expected no tool. Now the question requires a search, and when the model
answers without a tool, code drops the reply and runs document search with the
question (see [Agent and safety](#agent-and-safety)). In the last run this
happened once, on this question, and the answer says the documents do not
give the pay, with a cited passage from the budget debate.

The run before 22 September failed two checks, and I fixed both:

- Two answers gave a vote's result in their own words ("buvo priimtas") or not
  at all. The prompt now asks for every vote's published result, quoted as the
  tool gives it.
- The "no outcome guessed" check was a false positive: it matched *pritarta* in
  "ar jam pritarta" (whether it passed). The check now ignores such phrases.

**Limits of this evaluation.**

- 40 questions is a small set.
- RAGAs sees only the tool output as context, not the question or the tool's
  arguments, so a correct date or name taken from the question can count as
  unsupported. The earlier judge, the bot's own model, was lenient the other
  way: once it gave 1.00 to an answer that gave a speaker a reason the passage
  does not contain.
- The mechanical checks look for mistakes I have already seen. A new kind of
  mistake passes them until someone reads the answer.
- The set has no interview questions yet, because interviews were added later.
- The model gets one rewrite for an answer without links. I tested it on
  interview questions by hand, since the set has none.

## Optional tasks

| Level | Task | What I built |
| --- | --- | --- |
| Easy 1 | Conversation history and export | Conversations kept in Postgres and shown again by their link; download as JSON or Markdown |
| Easy 2 | Visualisation of the RAG process | Route, question parts, rewrites, and passages with BM25 rank, vector rank and RRF score |
| Easy 3 | Source citations | Inline links, checked in code against the returned sources |
| Medium 3 | Prompt injection protection | Rule-based screens, a planted-instruction test, link checks |
| Medium 5 | Token usage and costs | Per turn and in total, for chat, planning and rewriting |
| Medium 6 | Visualisation of tool results | Tables for votes, agreement and cohesion |
| Medium 10 | Logging and monitoring | Every answered turn saved in `query_log` (logging only, no dashboard) |
| Hard 1 | Hybrid search | BM25 and vectors fused with RRF in one SQL query |
| Hard 2 | A/B testing of RAG strategies | BM25, dense, hybrid and rewritten search compared on the same questions (offline, not a live test with users) |
| Hard 3 | Automated knowledge base updates | One button downloads new votes and stenograms, checks every vote against its page, loads them and creates embeddings. Another finds new YouTube videos. A YouTube interview is downloaded, transcribed, split by voice and embedded automatically; a person confirms the speakers on purpose |
| Hard 7 | RAG evaluation | 40 questions with mechanical checks and RAGAs |

## Limitations and next steps

- **Links, not claims.** The checks that always run prove that links are real, not
  that a source supports each sentence. A second model can check that too
  (`SUPPORT_CHECK=1`, [rag/support.py](rag/support.py)), but it is off by default.
  It caught 217 of 223 deliberately spoiled answers (wrong number, wrong speaker,
  reversed vote, invented reason), and rejected 5 of 70 good ones
  ([reports/support.md](reports/support.md)). One of those five really did give a
  wrong interview date; the other four were right, which is too many to reject. It
  adds about 1.2 seconds and $0.0007 to an answer. A rejected answer is rewritten
  once, then withheld. If the check itself fails, the answer is shown with a note
  that it was not checked.
- **Interviews are harder to search.** Speech recognition misspells words, so a
  search can miss what was said. All seven interview questions passed in the last
  full run, but in an earlier try two of them did not get the right passage.
- **Dates in vote searches.** Vote tools return only votes between the dates
  given. If there are none, they report the days of matching votes at other
  dates, which the app shows under the table and the answer cannot cite. The
  tool cannot tell a date the user gave from one the model took from another
  part of the question; the model is told to search again without it then.
- **Cost counter.** It does not include the embedding call for the question.
- **Logging.** Failed turns are saved with their conversation but not written to
  `query_log`.
- **Not live data.** The last vote is from 17 December 2026. New data comes only
  when someone presses the update button or runs `uv run python -m ingest.update
  run`.
- **YouTube search.** YouTube ranks searches by relevance, not date, so a new
  video can be found only later. Which MPs take part is guessed from titles and
  descriptions: the rules agree with my first, one-off guesses on 411 of 563
  videos, and a person always checks.
- **Splitting by voice.** The voice split can merge two people or split one
  person into many. A person must check every voice before an interview is
  loaded.
- **Deployment is built, not yet done.** [deploy/](deploy/README.md) runs the
  chat on one server with HTTPS, a database role that cannot change the record,
  limits per address, per conversation and per day, and retention. It was
  tested whole on a laptop, not yet on a public server. Run locally, the API
  uses the database's owner and has the default limits.

## Running it

You need [uv](https://docs.astral.sh/uv/), Docker and an OpenRouter API key. Set a
credit limit on the key first.

```bash
cp .env.example .env             # set CONTACT_EMAIL and OPENROUTER_API_KEY
uv sync --group rag --group docs --group eval
docker compose up -d db          # PostgreSQL 17 with pgvector, on port 5433
```

Build the knowledge base. The first run sends more than 10,000 requests with a
1-second delay between them, so it takes several hours. Every response is cached
in `data/raw/`, so later runs are fast.

```bash
uv run python -m ingest.seimas harvest     # MPs, fractions, sittings, agendas, votes
uv run python -m ingest.seimas verify      # compare the votes with the vote pages
uv run python -m ingest.seimas load
uv run python -m ingest.stenograms harvest && uv run python -m ingest.stenograms load
uv run python -m ingest.programmes harvest && uv run python -m ingest.programmes load
uv run python -m ingest.vtek harvest && uv run python -m ingest.vtek load
uv run python -m ingest.ethics harvest && uv run python -m ingest.ethics load
uv run python -m ingest.bills harvest && uv run python -m ingest.bills load
uv run python -m ingest.submitters load    # who submitted each bill; after every bills load
uv run python -m rag.retrieval stats       # word statistics for BM25
uv run python -m rag.embed --run           # embeddings, through OpenRouter
```

Then pair the programmes' promises with bills for the party pages. This runs on your
computer in about 2 minutes and costs nothing. Run it again after loading new bill
texts; new votes on a paired bill appear without it. The method, its measured
precision and its gaps are in `reports/promises.md`.

```bash
uv run --group docs --group rag python -m rag.promises load
```

Later, to add new votes and stenograms (the same steps as the update button):

```bash
uv run python -m ingest.update run
```

Start the chat. The web app (React and TypeScript, built with Vite) needs Node.
Build it once; the API then serves it at http://127.0.0.1:8000, and its
interactive documentation is at http://127.0.0.1:8000/docs:

```bash
uv sync --group rag --group api
(cd web && npm ci && npm run build)
uv run --group api uvicorn api.app:app --host 127.0.0.1 --port 8000
```

While working on the web app, run Vite's server instead, in another terminal with
the API running, and open http://127.0.0.1:5173. It reloads on every change and
sends `/api` to the API:

```bash
cd web && npm run dev
```

Its types come from the API's OpenAPI schema. After changing the API, update
them (CI checks that they are current):

```bash
uv run --group api python -m api.openapi > web/openapi.json && (cd web && npm run types)
```

Other useful commands:

```bash
uv run python -m rag.agent "Kaip vieningai 2025 metais balsavo Liberalų sąjūdžio frakcija?"
uv run python -m rag.tools cohesion LSF --since 2025-01-01   # one tool, no model
uv run python -m rag.explain -60069        # explain a vote in plain words (up to $0.05)
uv run python -m evaluation.run            # full evaluation with RAGAs (about $0.15)
uv run python -m evaluation.retrieval      # compare the search modes
```

The knowledge-base page (updates and YouTube interviews) also needs ffmpeg and
two more dependency groups:

```bash
uv sync --group rag --group docs --group eval --group youtube --group asr --group api --group kb
uv run streamlit run kb_app.py --server.address 127.0.0.1
uv run --group youtube python -m ingest.youtube_new run   # find new videos, without the page
```

### Deploying

[deploy/README.md](deploy/README.md) puts the chat on one server with Docker:
Postgres restored from a dump of the record, the chat image (`Dockerfile`), a
retention job, and Caddy for HTTPS. It lists what protects the deployment and
what it still lacks.

### Tests

`uv run --group api pytest` runs 333 tests. They cover the tools, search, the
agent, the API and the knowledge-base page against a real Postgres database, with
a scripted model instead of OpenRouter. `cd web && npm test` runs the web app in
Chrome with Playwright, against canned API responses: 18 tests, from an answer
with its tables, citations and sources to markup in tool arguments that must
stay text, and the English interface. GitHub Actions runs `ruff` and all tests on every push, on a new database
built from `db/schema.sql`.

### Project structure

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
  turnlog.py       the query log
  query.py         planning, splitting questions, rewriting searches
  retrieval.py     hybrid search: BM25, vectors and RRF
  validation.py    answer checks: evidence and links
  guard.py         screens for rule-breaking instructions and ranking requests
  tools.py         SQL for votes, agreement, cohesion and party votes
  people.py        finding MPs by the forms of their names
  embed.py         embeddings through OpenRouter
ingest/            download, parse, check and load each source
  update.py        the Seimas update button
  interviews/      YouTube interviews, one module per step: jobs, audio,
                   voices, worker, archive, store
  youtube_new.py   finding new YouTube videos
  appearances.py   guessing which MPs take part in a video
evaluation/        question set, evaluation runner, search comparison
bench/             embedding model benchmark
reports/           generated reports
db/schema.sql      database schema
db/roles.sql       the deployment's database roles
deploy/            a public deployment: compose file, settings, steps
Dockerfile         the chat's image: the API and the built web app
tests/
```

[PHASE1.md](PHASE1.md) explains how I checked the vote data,
[SOURCES.md](SOURCES.md) describes each source, and
[CHAT_MODEL.md](CHAT_MODEL.md) compares chat models.
