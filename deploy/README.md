# Deploying Seimoteka

One machine with Docker runs everything: Postgres with the record, the chat
(FastAPI serving the built web app), a job that deletes old conversations, a job
that collects new Seimas data (`update`), and
Caddy, which gets an HTTPS certificate for your domain. The database takes
about 1 GB. The image is 1.7 GB, with the app and the injection classifier, which takes about
700 MB of memory once loaded. So take a server with 4 GB of memory and 10 GB of disk, or
set `INJECTION_CHECK=0` to do without the classifier and use 2 GB. These are estimates,
not measured on a server. The
whole stack was tested on 2026-11-21 on a laptop, with `DOMAIN=localhost`.

## What protects it

| Risk | What is in place |
| --- | --- |
| The API changes the record | It connects as `seimoteka_api`, which can read everything and only add rows to `conversations`, `conversation_turns` and `query_log`, and change only the account, page-view, counter and answer-rating tables (`db/roles.sql`). Each query stops after 30 seconds. |
| Spending | At most 30 questions and 30 new conversations per IP address an hour, 40 questions per conversation, one question at a time in a conversation and 24 in all, and a ceiling of $2 a day on the cost the turns report, with an estimate held for each turn still running (`api/limits.py`). The OpenRouter key's own credit limit is the last line. |
| Free use | Three questions per browser without an account, and 15 a day per IP address, which catches cleared cookies. Reading the record needs no account (`api/accounts.py`). |
| Accounts | No passwords. Sessions, visitor cookies and codes are stored as hashes. A code works once, for 10 minutes and 5 tries. An account is not linked to what it asked, and its owner can delete it. |
| The update job changes user data | It connects as `seimoteka_update`, which writes only the record's tables and cannot read conversations, accounts or logs. |
| Stored questions | Deleted after 90 days, with their conversations and `query_log` rows, by the `retention` service as `seimoteka_retention`, which can only read and delete those three tables, the free-question counts, page views, sessions and sign-in codes. Before that it adds each finished day's totals to `counters`, which are kept. The page on how it works states the period this deployment uses. |
| Traffic in the clear | Caddy serves HTTPS only and redirects HTTP. Postgres and the app are not published. |
| Another app on this machine | Caddy also serves `video.getelbow.com` (gliutkus/getelbow, `video-server/`). It shares only the `seimoteka_proxy` network with Caddy, which has no way out to the internet or to the app and the database. |
| Who the client is | Caddy sets `X-Forwarded-For`; the app trusts it because only Caddy can reach the app. The address is used for the limits in memory and never stored. |

The limits count in the app's memory, so the app runs as one process; a
restart resets them. The daily cost does not include the embedding of each
question, a fraction of a cent.

## Steps

1. **Point a domain at the server** (an A record), and open ports 80 and 443.

2. **Settings.** On the server, in this repository:

   ```bash
   cp deploy/env.example deploy/.env
   python3 -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

   Fill in `deploy/.env` with the domain, four different passwords made as
   above, and an OpenRouter key **with a credit limit set** on openrouter.ai.
   The file is in `.gitignore`.

   Put your own email address in `ADMIN_EMAILS`: signed in with it, you have no
   question limits and see the statistics at `?p=admin`.

   Fill in `SMTP_*` and `MAIL_FROM` from a mail service, with the sending domain
   verified there (SPF and DKIM), or the codes land in spam.

   Google, Microsoft and Facebook are optional. Register an app with each,
   give it this redirect address, and put its id and secret in `deploy/.env`:

   | Service | Where | Redirect address |
   | --- | --- | --- |
   | Google | console.cloud.google.com, OAuth client, "Web application" | `https://<your domain>/api/auth/google/callback` |
   | Microsoft | entra.microsoft.com, App registrations, personal and work accounts | `https://<your domain>/api/auth/microsoft/callback` |
   | Facebook | developers.facebook.com, Facebook Login | `https://<your domain>/api/auth/facebook/callback` |

3. **The database.** On the server, start it empty:

   ```bash
   docker compose -f deploy/compose.yml --env-file deploy/.env up -d --wait db
   ```

   On the machine with the loaded database, send the record (see
   [Publishing data](#publishing-data)):

   ```bash
   PYTHONPATH=. uv run python deploy/publish.py user@server:/path/to/repository
   ```

4. **Roles.** On the server, once, and again after a change to `db/roles.sql`:

   ```bash
   docker compose -f deploy/compose.yml --env-file deploy/.env run --rm roles
   ```

5. **Start it:**

   ```bash
   docker compose -f deploy/compose.yml --env-file deploy/.env up -d --build
   ```

   Open `https://<your domain>`. Caddy gets the certificate on the first
   request; `docker compose -f deploy/compose.yml --env-file deploy/.env logs
   caddy` shows if it could not.

## Updating

- **New code:** by itself, after `bash deploy/auto.sh install`, run once on the
  server. Every two minutes it looks for a new commit on `main` and deploys it once
  its checks on GitHub have passed, with any change to `db/schema.sql` and
  `db/roles.sql`. If the new version does not start, the old one is put back.
  `journalctl -u seimoteka-deploy` shows what it did. By hand: `git pull`, then
  step 5 again.
- **New data:** by itself. At 06:00, 13:00 and 20:00 in Vilnius the `update` service
  (`ingest/daily.py`) reads agendas, votes, stenograms and bill texts, embeds them,
  explains new votes for at most `EXPLAIN_USD` a day, and rewrites the homepage's and
  the parties' files. What it did: `docker compose -f deploy/compose.yml --env-file
  deploy/.env logs update`. Now, instead of at the next hour: the same command with
  `exec update python -m ingest.daily`. Interviews, the MP roster, explanatory notes
  and ethics records still come from a local machine: publish them, below.
  A first start downloads every stenogram again unless `data/raw` and
  `data/seimas_stenograms_listed.json` are copied into the `data` volume first.
- **Schema changes**: run `db/schema.sql` on the database (it only adds what is
  missing), then `roles` again.

## Publishing data

Transcription and naming voices happen on a local machine, and so does anything
`update` does not collect. A publish sends the local record, but leaves alone what
the server collected: its votes, agendas and sittings, the documents it added
(numbered from 1,000,000,000), and its explanations unless the local one is newer.

```bash
PYTHONPATH=. uv run python deploy/publish.py --check        # what would be sent
PYTHONPATH=. uv run python deploy/publish.py user@server    # send it
```

The **Publish** button in the header of `?p=review` and `?p=bulk` runs the same
command, to `PUBLISH_TARGET` from the local `.env`. Put the app's code on the server
first when it shows something new about the data.

**Restart server**, beside it, starts the local server again with the new code and
`.env`. It refuses when the new code does not load. Bulk naming and a publish go on.

It needs SSH access to the server with a key, and `rsync` on both machines.

- The whole record is sent, but the server rewrites only the rows that differ, in
  one transaction. The site keeps answering from the old data until the end, and
  a failure or a cut connection leaves the old data in place.
- Conversations, accounts and logs are neither sent nor touched. Recordings and
  voice profiles are not in the database, so they cannot be sent.
- It stops if a table is listed neither as public nor as private, or if votes,
  MPs, documents or passages would shrink by more than a tenth.
- `publish.sql.gz` stays in the server's folder, as the last state sent.

## What it does not have

- No alerts. The statistics page (`?p=admin`) shows how turns ended, which steps fail and
  how long each takes, but someone has to look. The server itself is watched with
  `docker compose logs`.
- No backups of the conversations or accounts. The record itself can always be
  published again.
- No sign-in with Apple: it needs a paid developer account.
- No CAPTCHA. Someone using many addresses can still ask many questions until
  the daily ceiling stops everyone.
