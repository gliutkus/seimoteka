-- Roles for a deployment, so the public-facing API cannot change the record.
--
--   psql "$ADMIN_DATABASE_URL" -v ON_ERROR_STOP=1 \
--     -v api_password="$API_DB_PASSWORD" \
--     -v retention_password="$RETENTION_DB_PASSWORD" \
--     -v update_password="$UPDATE_DB_PASSWORD" -f db/roles.sql
--
-- seimoteka_api reads everything and may only add rows to the tables users
-- write to: conversations, conversation_turns and query_log. The account tables
-- (api/accounts.py), the page views, the counters and the answers' ratings are the only
-- ones it may also change, so a bug or an injection in the API cannot rewrite votes or
-- passages.
-- seimoteka_retention reads and deletes expired conversations, query_log rows,
-- visitors, page_views, and expired user_sessions / login_codes (api/retention.py), and
-- adds each day's totals to counters before their rows go; it has no access to the users
-- or user_identities tables.
-- seimoteka_update (ingest/daily.py) reads the record and writes the part of it that
-- it collects: agendas, votes, stenograms, bills and explanations. It cannot read
-- conversations, accounts or logs. Run this file again after schema changes; it is
-- idempotent.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'seimoteka_api') THEN
        CREATE ROLE seimoteka_api;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'seimoteka_retention') THEN
        CREATE ROLE seimoteka_retention;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'seimoteka_update') THEN
        CREATE ROLE seimoteka_update;
    END IF;
END
$$;

ALTER ROLE seimoteka_api
    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'api_password';
ALTER ROLE seimoteka_retention
    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'retention_password';
ALTER ROLE seimoteka_update
    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'update_password';
-- A runaway query ends instead of holding a connection.
ALTER ROLE seimoteka_api SET statement_timeout = '30s';
ALTER ROLE seimoteka_retention SET statement_timeout = '60s';

REVOKE ALL ON ALL TABLES IN SCHEMA public
    FROM seimoteka_api, seimoteka_retention, seimoteka_update;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO seimoteka_api, seimoteka_retention, seimoteka_update;

GRANT SELECT ON ALL TABLES IN SCHEMA public TO seimoteka_api;
GRANT INSERT ON conversations, conversation_turns, query_log TO seimoteka_api;
GRANT INSERT, UPDATE, DELETE ON users, user_identities, user_sessions, login_codes,
    visitors TO seimoteka_api;
GRANT INSERT, UPDATE ON page_views, counters, answer_feedback TO seimoteka_api;
GRANT USAGE ON SEQUENCE query_log_id_seq TO seimoteka_api;

GRANT SELECT, DELETE ON conversations, conversation_turns, query_log, visitors,
    page_views, user_sessions, login_codes
    TO seimoteka_retention;
GRANT SELECT ON answer_feedback TO seimoteka_retention;
GRANT SELECT, INSERT ON counters TO seimoteka_retention;

GRANT SELECT ON agenda_items, agenda_lines, bill_submissions, bill_submitters, chunks,
    corpus_stats, dataset_meta, document_subjects, documents, fractions, lexeme_stats,
    mp_fractions, mp_positions, mp_votes, mps, programme_passages, programme_sentences,
    promise_matches, sessions, sittings, terms, vote_explanations, votes
    TO seimoteka_update;
GRANT INSERT, UPDATE, DELETE ON agenda_items, chunks, corpus_stats, dataset_meta,
    documents, lexeme_stats, mp_votes, sessions, sittings, vote_explanations, votes
    TO seimoteka_update;
GRANT USAGE, SELECT, UPDATE ON SEQUENCE chunks_id_seq, documents_id_seq
    TO seimoteka_update;
