# The data: what is in it, how it was checked, how it is updated

[SOURCES.md](../SOURCES.md) describes each source and [PHASE1.md](../PHASE1.md) how the
vote data was checked.

## What is in it

All data is in one PostgreSQL database with pgvector. The votes are tables. The
documents are cut into chunks, and each chunk has a full-text search vector and
an embedding.

| Source | Data | One chunk is | Size |
| --- | --- | --- | --- |
| Seimas open data (XML API) | MPs, fractions, sittings, agendas, votes and each MP's choice | (tables, not chunks) | 148 MPs; 6,537 vote records, 4,430 of them with each MP's choice (the rest are quorum registrations); 620,424 choices |
| e-seimas.lrs.lt | Plenary stenograms | a speaker turn | 215 stenograms, 54,348 chunks |
| e-seimas.lrs.lt | Bill texts, every version | an article | 2,644 bills, 28,173 chunks |
| Central Electoral Commission (VRK) | 2024 election programmes | a programme section | 15 programmes, 49 chunks |
| Ethics and Procedures Commission | Findings | paragraphs of a finding | 49 findings, 555 chunks |
| VTEK | Decisions about MPs | paragraphs of a decision | 2 decisions, 156 chunks |
| e-seimas.lrs.lt | Explanatory notes of bills | an answer of the note | 919 notes, 22,209 chunks |
| YouTube | Interviews and talk shows, after a person says who speaks | a speaker turn | 32 interviews, 2,710 chunks |

A long turn, article or section is split into pieces of up to 1,500 characters
(900 for programmes). Each chunk starts with its context, for example the
speaker, or the bill and the article, so it makes sense on its own. The
embeddings are from `intfloat/multilingual-e5-large` (1,024 dimensions). Explanatory
notes are still being embedded; a chunk without a vector is found by its words only.

The last vote and the last stenogram in the data are from 17 December 2026. Newer ones
are added with the update button ([Updating](#updating)).

Before I built anything on the votes, I compared all 516,708 MP choices (up to
15 September) with the vote pages on the Seimas website. None were different.
An update from lrs.lt repeats this check before it loads anything; votes from the open
data portal are compared with the votes both sources have. The stenograms also
confirm the tallies of 3,270 of the 3,647 votes in sittings whose stenograms are
loaded: the chair reads the result out loud, for example "Balsavo 127 Seimo
nariai: 90 – už, 14 – prieš, 23 susilaikė".

## Two sources of votes

Since September 2026 lrs.lt answers the project's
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
- The portal has no agendas. The server reads them from the Seimas open data API at
  `apps.lrs.lt` (`ingest/agenda.py`), which answers it under the project's own name
  while it challenges the local machine. A refusal there stops it for a day. Vote
  pages on `www.lrs.lt` refuse the server too.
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

## Building it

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
uv run python -m ingest.notes harvest && uv run python -m ingest.notes load  # after bills
uv run python -m ingest.submitters load    # who submitted each bill; after every bills load
uv run python -m rag.retrieval stats       # word statistics for BM25
uv run python -m rag.embed --run           # embeddings, through OpenRouter
```

Then pair the programmes' promises with bills for the party pages. This runs on your
computer in about 2 minutes and costs nothing. Run it again after loading new bill
texts; new votes on a paired bill appear without it. The method, its measured
precision and its gaps are in [reports/promises.md](../reports/promises.md).

```bash
uv run --group docs --group rag python -m rag.promises load
```

Later, to add new votes and stenograms (the same steps as the update button):

```bash
uv run python -m ingest.update run
```

## Updating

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
  (see [Running it](../README.md#running-it)). On any other server the page says the recordings are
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

The knowledge-base page (updates and YouTube interviews) also needs ffmpeg and
two more dependency groups:

```bash
uv sync --group rag --group docs --group eval --group youtube --group asr --group api --group kb
uv run streamlit run kb_app.py --server.address 127.0.0.1
uv run --group youtube python -m ingest.youtube_new run   # find new videos, without the page
```
