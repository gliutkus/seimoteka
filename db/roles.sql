-- Roles for a deployment, so the public-facing API cannot change the record.
--
--   psql "$ADMIN_DATABASE_URL" -v ON_ERROR_STOP=1 \
--     -v api_password="$API_DB_PASSWORD" \
--     -v retention_password="$RETENTION_DB_PASSWORD" -f db/roles.sql
--
-- seimoteka_api reads everything and may only add rows to the tables users
-- write to: conversations, conversation_turns and query_log. The account tables
-- (api/accounts.py) and the page views are the only ones it may also change, so a bug
-- or an injection in the API cannot rewrite votes or passages.
-- seimoteka_retention may only read and delete what users left behind
-- (api/retention.py); it cannot see accounts. Run it again after schema changes; it is idempotent.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'seimoteka_api') THEN
        CREATE ROLE seimoteka_api;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'seimoteka_retention') THEN
        CREATE ROLE seimoteka_retention;
    END IF;
END
$$;

ALTER ROLE seimoteka_api
    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'api_password';
ALTER ROLE seimoteka_retention
    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'retention_password';
-- A runaway query ends instead of holding a connection.
ALTER ROLE seimoteka_api SET statement_timeout = '30s';

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM seimoteka_api, seimoteka_retention;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO seimoteka_api, seimoteka_retention;

GRANT SELECT ON ALL TABLES IN SCHEMA public TO seimoteka_api;
GRANT INSERT ON conversations, conversation_turns, query_log TO seimoteka_api;
GRANT INSERT, UPDATE, DELETE ON users, user_identities, user_sessions, login_codes,
    visitors TO seimoteka_api;
GRANT INSERT, UPDATE ON page_views TO seimoteka_api;
GRANT USAGE ON SEQUENCE query_log_id_seq TO seimoteka_api;

GRANT SELECT, DELETE ON conversations, conversation_turns, query_log, visitors,
    page_views, user_sessions, login_codes
    TO seimoteka_retention;
