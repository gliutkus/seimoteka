# Moving the chat from Streamlit to a web app

Plan, written 2026-11-21. All five steps are built: the API (`api/`), the web
app (`web/`), everything the Streamlit chat did (which is now removed), the
additions below, and a deployment (`deploy/`), tested on a laptop but not yet
run on a public server. See [Status](#status) at the end.

The Streamlit app (`app.py`) worked, but it could not be the public face of the
project: every click reruns the script, the layout is fixed, it is weak on a
phone, and it cannot give an answer its own link. The chat moves to a
TypeScript web app over a small Python API. The agent, the tools, the checks and
the database do not change.

## Decision

| Part | Choice |
| --- | --- |
| Frontend | React + TypeScript, built with Vite, as a static single-page app |
| Styling and components | Tailwind CSS; plain HTML tables (see Status, step 3) |
| Markdown | `react-markdown` without raw HTML, links open in a new tab with `rel="noopener noreferrer"` |
| API | FastAPI in Python, next to `rag/` |
| Streaming | Server-sent events (SSE): one event per item that `rag.agent.turn()` yields |
| Types shared by both sides | Pydantic models for the events and responses → OpenAPI → TypeScript types generated with `openapi-typescript` |
| Conversations | Kept on the server, in Postgres |
| JS package manager | npm, with `package-lock.json` committed |
| End-to-end tests | Playwright, against the API with the scripted model the tests already use |
| Knowledge-base page | Stays in Streamlit, run locally with `kb_app.py`. Since 2026-12-19 the interview review is also in the web app (`?p=review`, operator only), beside public pages with the reviewed interviews (`?p=interviu`) |

**Why not Next.js.** The backend is Python and stays Python. Next.js would add
a second server whose main feature, rendering on the server, this app does not
need: every page is a chat that streams from the API. A static build can be
served by FastAPI itself, so a deployment is one container and the database.

**Why not SvelteKit or Vue.** Both would work. React has the largest set of
ready components (tables, markdown, accessible dialogs) and is the one most
reviewers and employers can read.

**Why not keep Streamlit and restyle it.** Answer permalinks, a phone layout,
citations that show the passage on hover, and a clean SSE stream all fight
Streamlit's rerun model.

## The seam already exists

`rag.agent.turn()` yields plain dicts with a `type`:
`guard`, `clarify`, `plan`, `plan_error`, `searched_for_model`, `tool_call`, `tool_result`,
`tool_error`, `preview`, `recite`, `truncated`, `over_budget`, `ungrounded`,
`validation_error`, `answer`. The API sends each one as an SSE event, after
validating it with a Pydantic model. Only checked text reaches the browser, as
today: a `preview` event carries the answer so far, cut at its last sentence end,
only once it passes the link checks. Each `preview` replaces the one before, and
an empty one clears the answer (the model went back to calling tools). The final
`answer` replaces whatever was previewed.

## Conversations stay on the server

A follow-up question is read with the earlier turns and with what their tools
resolved (`rag/memory.py`), built from those turns' events. If the browser sent
the history, anyone could send a fake assistant turn or a fake "resolved" MP,
and the guard screens only the new question. So:

- `POST /api/conversations` creates a conversation and returns its id.
- The browser sends only the new question and the id.
- The server loads the earlier turns from Postgres, runs the turn, and saves it.
- A turn that a screen refused or that failed is saved but not shown to the
  model again, as `answered()` does today.

This also gives each answer a permanent link, which suits users who want to
fact-check the bot or send an answer to someone.

The conversation tables replace or extend `query_log`. They hold the questions
users type, so they need a retention limit (for example 90 days) and a line about
it on the page. See the ethics section of the README.

## API

| Method and path | Does |
| --- | --- |
| `POST /api/conversations` | New conversation, returns its id |
| `GET /api/conversations/{id}` | Its turns, with events, for reloading the page |
| `POST /api/conversations/{id}/turns` | Ask a question; the response is an SSE stream of events, ending with `answer` or `error` |
| `GET /api/turns/{id}` | One answer, for its permanent link |
| `GET /api/conversations/{id}/export?format=md\|json` | Download, as the Streamlit sidebar did |
| `GET /api/meta` | Model name, question length limit, last vote date, corpus figures |
| `GET /api/health` | For the host |

Limits for a public deployment are set in the API: question length, questions
per conversation and per IP address per hour, and a daily cost ceiling, checked
against the `cost_usd` the turns already report.

## What the new UI must keep (from `app.py`)

- [x] Question box with the 1,000-character limit
- [x] Answer streamed sentence by sentence, only checked text
- [x] "How it searched": route and question parts, rewrites, each tool call
      with its arguments, tool errors
- [x] Tables for `voting_record`, `find_votes`, `voting_agreement`,
      `fraction_cohesion` and `programme_votes`, with links to each vote
- [x] Passages with BM25 rank, vector rank and RRF score, and the phrasing that
      found each
- [x] A notice for each of `guard`, `clarify`, `searched_for_model`, `recite`, `truncated`,
      `over_budget`, `ungrounded`, `validation_error`, `plan_error`
- [x] Sources list per answer
- [x] Tokens and cost per turn and for the conversation; the model name
- [x] Download as JSON and Markdown; new conversation
- [x] Lithuanian interface text

## What it adds

- A start page with example questions to click, each with an English gloss,
  so a reviewer who does not read Lithuanian can try it.
- A permanent link for each answer (built in step 3).
- A citation shows its passage or vote on hover or tap.
- A layout that works on a phone.
- A short "how this works and what it will not do" page: primary sources only,
  refusals, what is stored.
- Lithuanian and English interface text. (The prompt asks for answers in the
  question's language, but an English question tried on 2026-11-21 was
  answered in Lithuanian; see Status, step 4.)
- Keyboard use and screen-reader labels.

## Repository layout

```
api/               FastAPI app: routes, SSE, conversation store, limits
web/               React app (Vite); `npm run build` writes web/dist,
                   which FastAPI serves at /
kb_app.py          runs the knowledge-base page locally (Streamlit)
kb_page.py         knowledge-base page, stays in Streamlit
```

FastAPI goes into a new `api` dependency group (`uv add --group api fastapi
uvicorn`). FastAPI's own `EventSourceResponse` streams the events, so no SSE
package is needed.

## Order of work

1. **API.** The conversation tables, routes and SSE around `turn()`. Tests with
   the scripted model and the test database. `uv run python -m rag.agent` keeps
   working unchanged.
2. **Bare web app.** Question box, streamed answer, sources. Generated types.
   One Playwright test for the full flow.
3. **Parity.** Every item in the list above. Then `app.py` is deleted and the
   README sections "The interface", "Running it" and "Project structure" are
   rewritten.
4. **Additions.** Start page, permalinks, citation previews, phone layout,
   English interface.
5. **Deployment.** One container (FastAPI with the built web app) and Postgres.
   A read-only database role with INSERT on the conversation tables only, the
   limits above, a credit limit on the OpenRouter key, and HTTPS.

Steps 1 and 2 are the minimum for a demo. Steps 3 and 5 are needed before
anyone outside can use it.

## Status

**Step 1, the API — built 2026-11-21.**

- `api/app.py` has every route in the table above. A turn is a POST whose
  response is an SSE stream of `data:` lines, each one JSON with a `type`: first
  `turn` (the id it is saved under), then the agent's events, then `answer` or
  `error`. The browser reads it with `fetch`, since `EventSource` only does GET.
- `api/events.py` has a Pydantic model for every event. Each event is validated
  before it is sent: one of an unknown shape ends the turn with `error`, so the
  browser never gets data that was not checked. The models are in the OpenAPI
  schema (`/openapi.json`), for `openapi-typescript`.
- A failed turn sends a fixed message. The exception is stored in
  `conversation_turns.error` for the operator and never sent, nor exported.
- `rag/conversation.py` holds which earlier turns the model may read, the
  sources and the downloads.
- Checked live on 2026-11-21: a cohesion question and the follow-up "O kaip
  vieningai ji balsavo 2026 metais?", which the server-side history resolved to
  the same fraction.

Open, for later steps:

- Two questions sent at once to one conversation both run, each without the
  other in its history.
- No limits yet on requests per IP address or on daily cost (step 5).
- No retention limit on `conversation_turns` yet (README, "Ethics and
  privacy").

(Step 5 settled the last three: see below.)

**Step 2, a bare web app — built 2026-11-21.**

- `web/`: React 19 and TypeScript, built with Vite 8, styled with Tailwind 4.
  TypeScript stays on 5.9: `openapi-typescript` needs its JavaScript API,
  which TypeScript 7 does not have.
- `src/api/schema.d.ts` is generated from `web/openapi.json`, which
  `python -m api.openapi` writes. CI fails if either is stale.
- The page has the question box (Enter sends, Shift+Enter adds a line), the
  answer as it streams, how it searched, the notices, the sources and the
  usage per turn and in total. Downloads and "Naujas pokalbis" are in the
  header. The conversation's id is in the address (`?c=…`), so a reload shows it
  again; a conversation is created with the first question, not on each visit.
- The answer is rendered with `react-markdown`: no raw HTML, no images, and
  links open in a new tab with `rel="noopener noreferrer"`.
- The API now ends a turn with a `sources` event, and a stored turn has
  `sources`, both from `rag/conversation.py`, so the list is worked out in one
  place for both interfaces.
- `web/tests/chat.spec.ts`: five Playwright tests in Chrome against canned
  API responses (an answer with sources, a reload, a failure, a cut-off
  stream, a withheld answer).
- Checked live on 2026-11-21 with the real API and model: a question about the
  Social Democrats' pension promise, answered with a link to the programme,
  shown again after a reload, and with no sideways scrolling at 375 px.

**Step 3, parity — built 2026-11-21.**

- `src/results.tsx` shows each tool's result from its `artifact`, as the
  Streamlit app did: vote tables with the vote page linked, agreement and
  cohesion with their period and definition, a party's programme passages beside
  its MPs' votes, and passages with how each phrasing found them, their BM25 and
  vector ranks and RRF score, and the text on opening. A source becomes a link
  only if it is an `http(s)` address.
- The tables are plain HTML in a box that scrolls sideways on a phone. TanStack
  Table would add sorting and filtering that no table here needs yet: the tools
  already return at most 20 rows, newest first.
- Each answer has "Nuoroda į šį atsakymą", `?t=<turn id>`: that answer alone,
  with how it was found and its sources, without the other questions of its
  conversation.
- FastAPI serves `web/dist` at `/` when it is built, so the chat is one server.
- `app.py` is deleted. The knowledge-base page runs alone with
  `uv run streamlit run kb_app.py` and needs no `KB_UPDATES` switch any more:
  running it is the choice. Its tests are unchanged. The three Streamlit chat
  tests became Playwright tests, among them one that tool arguments and errors
  with Markdown or HTML in them stay text and load nothing.
- Checked live on 2026-11-21 with the real model, served by FastAPI alone: Rima
  Baškienė's votes on VAT (a table of 20 votes), the Social Democrats' promise
  on pensions (passages with their ranks), and that answer's own page at 375 px
  with no sideways scrolling.

**Step 4, additions — built 2026-11-21.**

- **Start page.** Four example questions to click, each with its English gloss
  in the English interface. None names an MP, a fraction or a party: a fixed
  example about one of them would single it out. They cover a vote search, the
  parties' programmes, the sitting transcripts and a refusal ("Which MP is the
  worst?"). Each was asked live first. An example about Ethics Commission
  findings was dropped: the one that worked led with a finding about one named
  MP. The examples are sent in Lithuanian whatever the interface language.
- **Citation previews.** A link in an answer to something a tool returned shows
  it: a vote's subject, time, stage, result and the MP's choice, or a passage's
  document, date, speaker and text. It opens on hover and on keyboard focus;
  the small "i" button beside the link opens it on a phone and for screen
  readers, and Escape closes it. The preview is built from the turn's own tool
  results (`src/citations.tsx`), keyed by the URL as `new URL()` writes it, so
  percent-encoding does not matter.
- **English.** Every word of the interface is in `src/labels.ts` in both
  languages, behind one type, so a missing English label fails the type check.
  The language is the one chosen before on that browser, else Lithuanian if the
  browser asks for it, else English; `<html lang>` follows it. A failure is
  shown in the interface's language, not as the server's Lithuanian sentence.
  Cohesion's definition is `method_lt` in Lithuanian and `method` in English.
- **Answer language.** An English question ("What was said in Seimas sittings
  about defence funding?") was answered in Lithuanian, although the prompt asks
  for the question's language. The English interface says answers are usually
  in Lithuanian. Fixing it is a prompt change, to be measured with the
  evaluation.
- **How it works** (`?p=apie`): the sources, how an answer is made and
  checked, what it will not do, its limits, and what is stored and sent to the
  model provider, with the record's current figures from `/api/meta`.
- **Keyboard and screen readers.** Each turn is an `article` with
  `aria-busy` while it streams, the question box has a label, focus returns to
  it after an answer, and notices are `role="status"` or `role="alert"`.
- Fourteen Playwright tests, five of them new: a citation on hover and from its
  button, an example question, the English interface, switching language and
  keeping the choice, and the page on how it works.
- Checked live on 2026-11-21 in English: the pension example answered with six
  links, each with a preview, one opened by hovering; the start page and the
  page on how it works at 375 px with no sideways scrolling.

**Step 5, deployment — built 2026-11-21, not yet on a public server.**

- **Image.** `Dockerfile` builds the web app with Node, then installs only the
  `rag` and `api` groups with uv and serves both from one uvicorn process as a
  non-root user, with a health check. 642 MB. Streamlit and pandas moved from
  `rag` to a new `kb` group for this: only the knowledge-base page uses them, and
  they made the image 1.68 GB. CI builds the image on every push.
- **Limits** (`api/limits.py`), checked before a turn starts, so a refusal costs
  nothing: 30 questions and 30 new conversations per IP address an hour, 40
  questions per conversation, one question at a time per conversation (this
  closes "two questions at once" above), and $2 a day on the cost the turns of
  the last 24 hours report. Each is an environment variable. Refusals are 429,
  409 or 503 with a code as `detail`, which the web app words in its language.
  The counters are in memory: IP addresses are never stored, the app runs as one
  process, and a restart resets them.
- **Retention** (`api/retention.py`): turns, then empty conversations, then
  `query_log` rows older than `RETENTION_DAYS` (90), every 6 hours by a service
  of its own. `/api/meta` reports the period, and the page on how it works
  states it, or that none is set.
- **Database roles** (`db/roles.sql`): `seimoteka_api` reads everything and may
  only INSERT into `conversations`, `conversation_turns` and `query_log`, with a
  30-second statement timeout; `seimoteka_retention` may only read and delete
  those three. Checked: a real turn runs as `seimoteka_api`, and UPDATE, DELETE,
  INSERT into `chunks` and CREATE TABLE are refused.
- **HTTPS.** Caddy in front gets the certificate for `DOMAIN` and redirects HTTP.
  Only Caddy is published; it sets `X-Forwarded-For`, which uvicorn trusts
  because nothing else reaches the app.
- **Setup** (`deploy/README.md`): `.env` from `deploy/env.example`, the
  record sent by `deploy/publish.py`, which leaves conversations and accounts
  alone, then a one-shot `roles` service, so passwords never pass through a
  shell.
- Checked on 2026-11-21 with the whole stack on a laptop (`DOMAIN=localhost`):
  the dump restored (74,574 passages), a real question answered over HTTPS
  through Caddy, HTTP redirected to HTTPS, the fourth question in an hour
  refused with `Retry-After` when the limit was set to three, and retention run
  as its own role.

Since 2026-12-19 a turn is answered in a thread of its own and saved when it
ends, also when the browser has disconnected.

Still open: no admin page or
backups of the conversations; and the answer-language issue in step 4.

**Accounts — built 2026-12-19, real providers not yet tried.**

- Three questions without an account, then sign-in (`api/accounts.py`). Reading
  stays open to everyone. A failed question uses up nothing.
- Counted per browser by a cookie, with 15 a day per IP address in memory.
- Sign-in with a six-digit code by email, or Google, Microsoft or Facebook. Each
  is offered only when its keys are set; with none set there is no limit.
- An address opens an existing account only when it is proven: by a code, or by
  Google. Microsoft and Facebook people get an account with no address.
- The operator's account (`ADMIN_EMAILS`) has no limits and sees the statistics
  (`?p=admin`, `api/stats.py`): pages, sources, next steps, time, and questions.
  There are no visitor counts or longer paths: that would need an identifier, and
  so consent.
- Later: choosing parties or topics to get news about. That is data about
  political views, so it needs explicit consent, and an address for everyone.

**Vote pages and MP profiles — built 2026-11-22.**

Asked for after step 5: a vote shown like the Seimas page's hemicycle, and a
card for each MP on hover with their photo, a short bio, recent statements,
interviews, articles, recent votes and "which way they lean".

- **A vote's page** (`?v=<vote id>`, `GET /api/votes/{id}`): subject, stage,
  time, result and a link to the Seimas page; a tally bar; a hemicycle with one
  dot per listed MP in the colour of their choice; and tables by fraction and by
  MP. The record has no seating plan, so the dots are grouped by fraction,
  largest first, and the page says that the order says nothing about views.
  Every vote subject in an answer's tables, and every cited vote's preview,
  links to it.
- **An MP's card** (`GET /api/mps/{id}/card`), on hovering a dot or a name,
  focusing it, or tapping its "i" button: fraction, nominating party, how
  elected, terms; how often they voted as their own fraction did and how often
  they voted at all; their three newest votes with a subject; their two newest
  speeches in sittings and newest reviewed interview. Names in the result
  tables become cards when they are exactly a current MP's full name
  (`GET /api/mps`).
- **An MP's profile** (`?mp=<id>`, `GET /api/mps/{id}`): all of that at length,
  how often they voted as each fraction did, current positions, and the Ethics
  Commission findings and VTEK decisions about them, listed the same way for
  every MP (an empty list says so).
- **The figures** (`api/record.py`) compare the MP with the most common choice of
  the *other* voting members of a fraction at each vote, so an MP does not count
  towards the choice they are compared with. Votes where fewer than two others
  voted, or the most common choice is tied, are left out. Each figure shows its
  definition, in both languages. The card's figure takes about 0.1 s; the
  comparison with every fraction about 1 s, kept in memory until the record
  changes.
- **Speeches** leave out passages spoken as the sitting's chair (starting
  "PIRMININKAS" or "PIRMININKĖ", about 17,700 passages): procedure, not
  statements. The page says so. One passage per agenda item, newest first.

Left out, and why:

- **"Which way they lean."** A leaning is a judgement about a person, which
  the neutrality rule rules out. The figures above describe votes instead, the
  same for every MP.
- **Articles.** News is not a primary document; it would take the project into
  the territory "primary documents only" keeps it out of.
- **The official bio.** It is not in the XML services: the members service has
  only a link to each MP's page on www.lrs.lt, which refuses the project's client
  (a Cloudflare check, 2026-11-22). The card links to the official page instead. A
  bio written by the model would break "no claim without a source". Photos were
  left out too, until December 2026: they now come from VRK's 2024 candidate pages
  ([sources and use](web/public/portraits/README.md)).
- **Votes without a subject.** The newest day's 35 votes have no subject or
  result yet. The card and profile list the newest votes that have one; those
  35 still have their own pages.

Found on the way: on 2026-11-22 `www.lrs.lt` returned 403 to the project's client
and `apps.lrs.lt` timed out (one request each). If that lasts, the data update
(`ingest.update`) cannot run, since it reads both.

