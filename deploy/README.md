# Deploying Seimoteka

One machine with Docker runs everything: Postgres with the record, the chat
(FastAPI serving the built web app), a job that deletes old conversations, and
Caddy, which gets an HTTPS certificate for your domain. The database takes
about 1 GB. The image is 1.7 GB, with the app and the injection classifier, which takes about
700 MB of memory once loaded. So take a server with 4 GB of memory and 10 GB of disk, or
set `INJECTION_CHECK=0` to do without the classifier and use 2 GB. These are estimates,
not measured on a server. The
whole stack was tested on 2026-11-21 on a laptop, with `DOMAIN=localhost`.

## What protects it

| Risk | What is in place |
| --- | --- |
| The API changes the record | It connects as `seimoteka_api`, which can read everything and only add rows to `conversations`, `conversation_turns` and `query_log`, and change only the account and page-view tables (`db/roles.sql`). Each query stops after 30 seconds. |
| Spending | At most 30 questions and 30 new conversations per IP address an hour, 40 questions per conversation, one question at a time in a conversation, and a ceiling of $2 a day on the cost the turns report (`api/limits.py`). The OpenRouter key's own credit limit is the last line. |
| Free use | Three questions per browser without an account, and 15 a day per IP address, which catches cleared cookies. Reading the record needs no account (`api/accounts.py`). |
| Accounts | No passwords. Sessions, visitor cookies and codes are stored as hashes. A code works once, for 10 minutes and 5 tries. An account is not linked to what it asked, and its owner can delete it. |
| Stored questions | Deleted after 90 days, with their conversations and `query_log` rows, by the `retention` service as `seimoteka_retention`, which can only read and delete those three tables, the free-question counts, page views, sessions and sign-in codes. The page on how it works states the period this deployment uses. |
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

3. **The record.** On the machine with the loaded database, dump it without the
   conversations, accounts and logs of local use:

   ```bash
   docker compose exec -T db pg_dump -U seimas -d seimas -Fc --no-owner --no-privileges --exclude-table-data=conversations --exclude-table-data=conversation_turns --exclude-table-data=query_log --exclude-table-data=users --exclude-table-data=user_identities --exclude-table-data=user_sessions --exclude-table-data=login_codes --exclude-table-data=visitors --exclude-table-data=page_views > seimoteka.dump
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
- **New data:** See [daily operations](operations.md) for the batch command,
  current manual steps and proposed worker. The full dump and restore above
  is for initial setup only. Replacing a live database with a local dump
  would discard accounts and conversations. Use a validated record-only
  import and back up the live database first.
- **Schema changes**: run `db/schema.sql` on the database (it only adds what is
  missing), then `roles` again.

## What it does not have

- No alerts. The statistics page (`?p=admin`) shows how turns ended, which steps fail and
  how long each takes, but someone has to look. The server itself is watched with
  `docker compose logs`.
- No backups of the conversations or accounts. The record itself can always be restored
  from a dump.
- No sign-in with Apple: it needs a paid developer account.
- No CAPTCHA. Someone using many addresses can still ask many questions until
  the daily ceiling stops everyone.
