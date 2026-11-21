# Deploying Seimoteka

One machine with Docker runs everything: Postgres with the record, the chat
(FastAPI serving the built web app), a job that deletes old conversations, and
Caddy, which gets an HTTPS certificate for your domain. The database takes
about 700 MB and the image about 650 MB, so a small Linux server (2 GB of memory,
10 GB of disk) should do; that is an estimate, not measured on a server. The
whole stack was tested on 2026-11-21 on a laptop, with `DOMAIN=localhost`.

## What protects it

| Risk | What is in place |
| --- | --- |
| The API changes the record | It connects as `seimoteka_api`, which can read everything and only add rows to `conversations`, `conversation_turns` and `query_log` (`db/roles.sql`). Each query stops after 30 seconds. |
| Spending | At most 30 questions and 30 new conversations per IP address an hour, 40 questions per conversation, one question at a time in a conversation, and a ceiling of $2 a day on the cost the turns report (`api/limits.py`). The OpenRouter key's own credit limit is the last line. |
| Stored questions | Deleted after 90 days, with their conversations and `query_log` rows, by the `retention` service as `seimoteka_retention`, which can only read and delete those three tables. The page on how it works states the period this deployment uses. |
| Traffic in the clear | Caddy serves HTTPS only and redirects HTTP. Postgres and the app are not published. |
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

   Fill in `deploy/.env` with the domain, three different passwords made as
   above, and an OpenRouter key **with a credit limit set** on openrouter.ai.
   The file is in `.gitignore`.

3. **The record.** On the machine with the loaded database, dump it without the
   conversations and logs of local use:

   ```bash
   docker compose exec -T db pg_dump -U seimas -d seimas -Fc --no-owner --no-privileges --exclude-table-data=conversations --exclude-table-data=conversation_turns --exclude-table-data=query_log > seimoteka.dump
   ```

   Copy `seimoteka.dump` (about 400 MB) to the repository's folder on the
   server.

4. **Database, record and roles:**

   ```bash
   docker compose -f deploy/compose.yml --env-file deploy/.env up -d db
   ```

   ```bash
   docker compose -f deploy/compose.yml --env-file deploy/.env run --rm restore
   ```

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

- **New code:** `git pull`, then step 5 again.
- **New data:** update the local database (`uv run python -m ingest.update
  run`), then dump and restore it again. Stop the app first, restore into an
  empty database (`down`, remove the `seimoteka_pgdata` volume, then steps 4
  and 5), and the conversations are lost; or restore only the record's tables.
  The deployment has no update button on purpose: the knowledge-base page
  writes to the database and stays on a local machine.
- **Schema changes** to the tables the API writes: run `roles` again after them.

## What it does not have

- No login and no admin page. Watching it means `docker compose logs` and SQL.
- No backups of the conversations. The record itself can always be restored
  from a dump.
- No CAPTCHA. Someone using many addresses can still ask many questions until
  the daily ceiling stops everyone.
