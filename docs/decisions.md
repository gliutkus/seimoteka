# Decisions and trade-offs

## Data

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
  over about 74,500 chunks took about 150 ms; there are 108,200 now.
- *Trade-off:* it will get slow if the corpus grows many times. Then I would add
  an HNSW index and test it together with the filters.

## Search

**The embedding model was chosen with a benchmark.** I tested 11 embedding
models from OpenRouter, some in several sizes, on 24 real Lithuanian questions
([reports/embeddings.md](../reports/embeddings.md)). MRR@10:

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

**Hybrid search with rewrites, checked again on more questions.** An earlier test on 10
questions had BM25 with rewrites ahead of hybrid search, and was too small to act on. The
new one adds 60 questions written by a model from randomly drawn passages, searched
without a bill number or a date ([reports/retrieval.md](../reports/retrieval.md)):

| 60 questions | Hit@1 | Hit@5 | Hit@10 | MRR |
| --- | --- | --- | --- | --- |
| BM25 | 0.60 | 0.87 | 0.90 | 0.70 |
| Vectors | 0.62 | 0.92 | 0.93 | 0.73 |
| Hybrid | 0.57 | 0.90 | 0.93 | 0.72 |
| BM25 + rewrites | 0.43 | 0.87 | 0.93 | 0.62 |
| Hybrid + rewrites | 0.50 | 0.92 | 0.95 | 0.68 |

- *What it shows:* the earlier lead of BM25 with rewrites is gone. Hybrid with rewrites
  finds the passage most often among the first 10, and rewrites push it down from the
  first place. The model reads several passages, so being among them matters more than
  being first.
- *Decision:* keep hybrid search with rewrites.
- *Trade-off:* the gaps are one to three questions, so this is no proof that it is
  better than vectors alone, which are simpler. Rewrites cost one more model call.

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

## Agent and safety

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
  goes through the [answer checks](../README.md#answer-checks). Asking is not enough:
  `gemini-2.5-flash` through OpenRouter ignores `tool_choice="required"` on some
  questions (see [Evaluation](../README.md#evaluation)). When it answers without a tool, its
  reply is dropped and code runs document search with the question.
- *Trade-off:* code's search uses the question as written, which may find less
  than a search the model would have phrased with filters.
- *Trade-off:* sometimes a good answer is replaced by a fixed message. I tried
  two stricter rules and dropped them for this reason. "A link in every
  paragraph" would have hidden 3 of the 30 tool-based answers in my last
  evaluation run, and all 3 were correct. "A question about votes and speeches
  needs both kinds of evidence" would hide a correct vote answer whenever the
  speech search found nothing.

**Prompt injection: fixed rules, then a local classifier.** The fixed screens
(`rag/guard.py`) refuse the phrasings I wrote down, in Lithuanian and English, after
undoing full-width, invisible and look-alike letters. Alone they caught none of 30 new
attempts written to go around them, in four languages. So an open multilingual classifier
(`rag/injection.py`) reads every question and every retrieved passage as well.

- *Why this model:* I compared six classifiers and chat models
  ([reports/injection.md](../reports/injection.md)). The chat models were a little better
  (29 of 30, against 27), but they would send each question to another company, cost money
  and add a call. The classifier used by the LLM Guard library stopped 14 of 30 ordinary
  Lithuanian questions, so it was useless here.
- *Why two thresholds:* a question is stopped at a score of 0.5, a passage at 0.9. At 0.5
  it left out 7 of 150 genuine interview passages, because garbled speech recognition
  looks odd to it. At 0.9 it leaves out 3, and catches 24 of 30 planted attempts instead
  of 25 ([reports/injection_record.md](../reports/injection_record.md)).
- *Trade-off:* about 700 MB of memory, and a few genuine interview passages lost. It is a
  filter and not a guarantee: the tools can only read, and the answer checks still apply.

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

**A cheap and fast chat model.** `openai/gpt-6-luna`, with `anthropic/claude-haiku-5.5`
answering when its calls fail. The comparison is in [CHAT_MODEL.md](../CHAT_MODEL.md).

- *Trade-off:* a cheap model sometimes describes a speaker's words too loosely. The
  evaluation asks each question three times, because a model does not always answer the
  same way.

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
