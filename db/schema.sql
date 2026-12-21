-- Seimas accountability RAG: one Postgres for the structured record (tool
-- calls) and the chunk store (retrieval). Term 10 scope; see PHASE1.md.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- -------------------------------------------------------------- dimensions

CREATE TABLE IF NOT EXISTS terms (
    id          INTEGER PRIMARY KEY,          -- kadencijos_id, e.g. 10
    label       TEXT NOT NULL,                -- '2024–2028 metų kadencija'
    date_from   DATE,
    date_to     DATE
);

CREATE TABLE IF NOT EXISTS sessions (
    id          BIGINT PRIMARY KEY,           -- sesijos_id
    term_id     INTEGER NOT NULL REFERENCES terms(id),
    number      INTEGER,                      -- running session number
    label       TEXT NOT NULL,                -- '3 eilinė', 'neeilinė'
    date_from   DATE,
    date_to     DATE                          -- NULL while the session is open
);

CREATE TABLE IF NOT EXISTS mps (
    id              BIGINT PRIMARY KEY,       -- asmens_id; one row per person (term-10 scope)
    term_id         INTEGER NOT NULL REFERENCES terms(id),
    first_name      TEXT NOT NULL,
    last_name       TEXT NOT NULL,
    full_name       TEXT GENERATED ALWAYS AS (first_name || ' ' || last_name) STORED,
    -- Diacritic-folded case forms of every name part (ingest.names), so both
    -- "Žemaitaičio" and "zemaitaicio" resolve to Žemaitaitis.
    name_variants   TEXT[] NOT NULL DEFAULT '{}',
    gender          CHAR(1),                  -- 'V' / 'M' as published
    nominated_by    TEXT,                     -- iškėlusi_partija, dash-normalised
    elected_via     TEXT CHECK (elected_via IN ('list', 'constituency')),
    constituency    TEXT,
    constituency_no INTEGER,
    terms_served    INTEGER,                  -- kadencijų_skaičius, including this one
    date_from       DATE NOT NULL,            -- mandate
    date_to         DATE,                     -- NULL while the mandate is open
    source_url      TEXT
);

CREATE INDEX IF NOT EXISTS mps_lastname_trgm ON mps USING gin (last_name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS mps_name_variants ON mps USING gin (name_variants);
CREATE INDEX IF NOT EXISTS mps_nominated_by ON mps (nominated_by);

-- Fractions, including Mišri Seimo narių grupė (the mixed group), which the
-- roster models as a body whose members hold 'Frakcijos narys' roles.
CREATE TABLE IF NOT EXISTS fractions (
    id       BIGINT PRIMARY KEY,              -- padalinio_id
    term_id  INTEGER NOT NULL REFERENCES terms(id),
    name     TEXT NOT NULL,                   -- whitespace-normalised
    -- Abbreviation printed on vote records (LSDPF, TS-LKDF, MSNG ...), derived
    -- at load from which members carried it while in the fraction.
    abbrev   TEXT UNIQUE
);

-- Membership is temporal: members change fractions mid-term.
CREATE TABLE IF NOT EXISTS mp_fractions (
    mp_id        BIGINT NOT NULL REFERENCES mps(id),
    fraction_id  BIGINT NOT NULL REFERENCES fractions(id),
    role         TEXT NOT NULL,               -- raw and gendered: narys / narė / seniūnas ...
    date_from    DATE NOT NULL,
    date_to      DATE,                        -- inclusive; NULL = current
    PRIMARY KEY (mp_id, fraction_id, date_from)
);

CREATE INDEX IF NOT EXISTS mp_fractions_fraction ON mp_fractions (fraction_id);
CREATE UNIQUE INDEX IF NOT EXISTS mp_fractions_one_open
    ON mp_fractions (mp_id) WHERE date_to IS NULL;

-- Committees, commissions, the board, and chamber posts such as Speaker.
CREATE TABLE IF NOT EXISTS mp_positions (
    mp_id      BIGINT NOT NULL REFERENCES mps(id),
    body_id    BIGINT,                        -- padalinio_id; NULL for chamber posts
    body_name  TEXT NOT NULL,                 -- 'Seimas' for chamber posts
    role       TEXT NOT NULL,
    date_from  DATE NOT NULL,
    date_to    DATE,
    PRIMARY KEY (mp_id, body_name, role, date_from)
);

-- ---------------------------------------------------------------- sittings

CREATE TABLE IF NOT EXISTS sittings (
    id             BIGINT PRIMARY KEY,        -- posėdžio_id
    session_id     BIGINT NOT NULL REFERENCES sessions(id),
    term_id        INTEGER NOT NULL REFERENCES terms(id),
    number         TEXT,
    kind           TEXT,                      -- Rytinis / Vakarinis / Nenumatytas posėdis
    starts_at      TIMESTAMPTZ,
    ends_at        TIMESTAMPTZ,
    stenogram_url  TEXT,
    protocol_url   TEXT,
    page_url       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sittings_session ON sittings (session_id);

-- One row per agenda question STAGE, as published by ad_sp_darbotvarke.
-- Times are planned; the chamber routinely runs past them.
CREATE TABLE IF NOT EXISTS agenda_items (
    id            BIGINT PRIMARY KEY,         -- darbotvarkės_klausimo_id
    sitting_id    BIGINT NOT NULL REFERENCES sittings(id),
    number        TEXT,                       -- as printed, e.g. '1-4.'
    title         TEXT NOT NULL,
    stage         TEXT,                       -- Pateikimas / Svarstymas / Priėmimas, or NULL
    bill_number   TEXT,
    document_url  TEXT,
    planned_from  TIME,
    planned_to    TIME,
    rapporteurs   TEXT[] NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS agenda_items_sitting ON agenda_items (sitting_id);
CREATE INDEX IF NOT EXISTS agenda_items_bill ON agenda_items (bill_number);
CREATE INDEX IF NOT EXISTS agenda_items_bill_prefix ON agenda_items (bill_number text_pattern_ops);
CREATE INDEX IF NOT EXISTS agenda_items_title_trgm ON agenda_items USING gin (title gin_trgm_ops);
CREATE INDEX IF NOT EXISTS agenda_items_title_fts
    ON agenda_items USING gin (to_tsvector('lithuanian', coalesce(title, '')));

-- The sitting page numbers its agenda lines in a second id space. Some vote
-- pages point only here, typically procedural votes with no question title.
CREATE TABLE IF NOT EXISTS agenda_lines (
    id          BIGINT PRIMARY KEY,           -- p_svarst_kl_stad_id
    sitting_id  BIGINT NOT NULL REFERENCES sittings(id),
    ordinal     INTEGER NOT NULL,
    title       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS agenda_lines_sitting ON agenda_lines (sitting_id);
CREATE INDEX IF NOT EXISTS agenda_lines_title_fts
    ON agenda_lines USING gin (to_tsvector('lithuanian', coalesce(title, '')));

-- ------------------------------------------------------------------- votes

CREATE TABLE IF NOT EXISTS votes (
    id               BIGINT PRIMARY KEY,      -- balsavimo_id (negative, descending)
    term_id          INTEGER NOT NULL REFERENCES terms(id),
    sitting_id       BIGINT REFERENCES sittings(id),
    agenda_item_id   BIGINT REFERENCES agenda_items(id),  -- vote page p_kl_stad_id
    agenda_line_id   BIGINT REFERENCES agenda_lines(id),  -- vote page p_svarst_kl_stad_id
    voted_at         TIMESTAMPTZ NOT NULL,
    question         TEXT,                    -- as printed on the vote page; may be empty
    formulation      TEXT,                    -- 'Formuluotė': what the motion actually was
    -- An alternative vote sets motion A against motion B: total_for counts A,
    -- total_against counts B, and choices are 'a' / 'b'. NULL: page not read.
    kind             TEXT CHECK (kind IN ('standard', 'alternative')),
    formulation_a    TEXT,
    formulation_b    TEXT,
    bill_number      TEXT,
    result           TEXT,                    -- as published: pritarta, nepritarta ...
    total_for        INTEGER NOT NULL,
    total_against    INTEGER NOT NULL,
    total_abstain    INTEGER NOT NULL,
    total_voted      INTEGER NOT NULL,        -- balsavo = for + against + abstain
    total_members    INTEGER NOT NULL,        -- viso
    -- About a third of vote ids carry no individual results (balsavo = 0 and
    -- every choice empty). They have no mp_votes rows; exclude them everywhere.
    has_individual_results BOOLEAN GENERATED ALWAYS AS (total_voted > 0) STORED,
    source_url       TEXT NOT NULL,           -- open-data XML
    page_url         TEXT NOT NULL            -- the Seimas page a citation links to
);
-- 'portal': from the national open data portal, not compared with the vote page;
-- non-voters and fractions are worked out (ingest/portal.py).
ALTER TABLE votes ADD COLUMN IF NOT EXISTS record_source TEXT NOT NULL
    DEFAULT 'seimas' CHECK (record_source IN ('seimas', 'portal'));

CREATE INDEX IF NOT EXISTS votes_voted_at ON votes (voted_at);
CREATE INDEX IF NOT EXISTS votes_sitting ON votes (sitting_id);
CREATE INDEX IF NOT EXISTS votes_agenda_item ON votes (agenda_item_id);
CREATE INDEX IF NOT EXISTS votes_agenda_line ON votes (agenda_line_id);
CREATE INDEX IF NOT EXISTS votes_bill ON votes (bill_number);
CREATE INDEX IF NOT EXISTS votes_bill_prefix ON votes (bill_number text_pattern_ops);
CREATE INDEX IF NOT EXISTS votes_question_trgm ON votes USING gin (question gin_trgm_ops);
-- It indexed other words than the topic search reads (rag/tools.py: the vote with
-- its agenda titles, from three tables), so no query could use it.
DROP INDEX IF EXISTS votes_text_fts;
CREATE INDEX IF NOT EXISTS votes_listed_source_at
    ON votes (record_source, voted_at DESC) WHERE has_individual_results;

CREATE TABLE IF NOT EXISTS mp_votes (
    vote_id          BIGINT NOT NULL REFERENCES votes(id) ON DELETE CASCADE,
    mp_id            BIGINT NOT NULL REFERENCES mps(id),
    -- A blank on the Seimas vote page means the member did not vote. The page
    -- does not distinguish absent from present-but-not-voting, so neither do
    -- we: 'nebalsavo', never 'nedalyvavo'. Abstention is an affirmative act.
    choice           TEXT NOT NULL
        CHECK (choice IN ('uz', 'pries', 'susilaike', 'nebalsavo', 'a', 'b')),
    -- As of the vote, from the vote page. The open-data XML's frakcija gives
    -- current membership, not membership at the vote, so it is not used.
    -- NULL = no fraction at that moment (e.g. while serving as Speaker).
    fraction_abbrev  TEXT,
    PRIMARY KEY (vote_id, mp_id)
);

-- Covering indexes on mp_votes serve both point lookups and index-only scans.
DROP INDEX IF EXISTS mp_votes_mp;
CREATE INDEX IF NOT EXISTS mp_votes_mp_covering
    ON mp_votes (mp_id, vote_id) INCLUDE (choice, fraction_abbrev);
DROP INDEX IF EXISTS mp_votes_fraction;
CREATE INDEX IF NOT EXISTS mp_votes_fraction_covering
    ON mp_votes (fraction_abbrev, vote_id) INCLUDE (choice, mp_id);

-- Provenance for the answer layer: what the record is current to.
CREATE TABLE IF NOT EXISTS dataset_meta (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ------------------------------------------------------------------ corpus

CREATE TABLE IF NOT EXISTS documents (
    id          BIGSERIAL PRIMARY KEY,
    -- stenogram | programme | vtek | ethics | bill | explanatory_note |
    -- youtube_interview
    doc_type    TEXT NOT NULL,
    title       TEXT,
    doc_date    DATE,
    term_id     INTEGER,
    source_url  TEXT NOT NULL,
    metadata    JSONB NOT NULL DEFAULT '{}',  -- source facts, e.g. appeal and annulment
    fetched_at  TIMESTAMPTZ DEFAULT now(),
    UNIQUE (source_url)
);
CREATE INDEX IF NOT EXISTS documents_type_date ON documents (doc_type, doc_date DESC);
CREATE INDEX IF NOT EXISTS documents_interview_video
    ON documents ((metadata->>'video_id')) WHERE doc_type = 'youtube_interview';

-- The MPs a finding or decision is about: every member its title names, so a
-- joint finding belongs to each of them.
CREATE TABLE IF NOT EXISTS document_subjects (
    document_id  BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    mp_id        BIGINT NOT NULL REFERENCES mps(id),
    PRIMARY KEY (document_id, mp_id)
);

CREATE INDEX IF NOT EXISTS document_subjects_mp ON document_subjects (mp_id);

CREATE TABLE IF NOT EXISTS chunks (
    id            BIGSERIAL PRIMARY KEY,
    document_id   BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    ordinal       INTEGER NOT NULL,
    content       TEXT NOT NULL,
    -- speaker-turn metadata: this is what makes "what did X say about Y" work
    speaker_name  TEXT,
    speaker_mp_id BIGINT REFERENCES mps(id),
    fraction      TEXT,
    doc_type      TEXT,
    doc_date      DATE,
    source_url    TEXT,
    sitting_id    BIGINT REFERENCES sittings(id),   -- stenograms: the sitting
    section       TEXT,        -- the heading a chunk falls under: agenda item, party, article
    section_at    TIMESTAMPTZ, -- when that section started, where the source says
    bill_number   TEXT,
    -- This Postgres ships a Lithuanian Snowball stemmer, verified to fold case
    -- endings and stem alternations (Žemaitaičio -> žemaitait, mokesčių ->
    -- mokest), so no external lemmatiser is needed. It also stems the surname
    -- Balsys and the verb balsuoti to one lexeme: resolve people through
    -- mps.name_variants, never through full-text rank.
    tsv           tsvector GENERATED ALWAYS AS (to_tsvector('lithuanian', content)) STORED,
    embedding     vector(1024),
    UNIQUE (document_id, ordinal)
);

CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS chunks_speaker ON chunks (speaker_mp_id);
CREATE INDEX IF NOT EXISTS chunks_doc_type ON chunks (doc_type);
CREATE INDEX IF NOT EXISTS chunks_date ON chunks (doc_date);

-- Upgrades for databases created from an earlier version of this file.
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS sitting_id BIGINT REFERENCES sittings(id);
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS section TEXT;
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS section_at TIMESTAMPTZ;
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS bill_number TEXT;
CREATE INDEX IF NOT EXISTS chunks_sitting ON chunks (sitting_id);
CREATE INDEX IF NOT EXISTS chunks_bill ON chunks (bill_number);
CREATE INDEX IF NOT EXISTS chunks_bill_prefix ON chunks (bill_number text_pattern_ops);
CREATE INDEX IF NOT EXISTS chunks_speaker_type_date
    ON chunks (speaker_mp_id, doc_type, doc_date DESC)
    WHERE speaker_mp_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS chunks_type_date ON chunks (doc_type, doc_date DESC);
CREATE INDEX IF NOT EXISTS chunks_type_section ON chunks (doc_type, section);
CREATE INDEX IF NOT EXISTS chunks_unembedded ON chunks (id) WHERE embedding IS NULL;
-- No vector index: an approximate one can miss passages once filters apply
-- (docs/decisions.md). Earlier versions made one.
DROP INDEX IF EXISTS chunks_embedding_hnsw;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS metadata JSONB NOT NULL DEFAULT '{}';
-- documents.subject_mp_id held a single MP; a joint finding names several.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = 'documents' AND column_name = 'subject_mp_id'
    ) THEN
        INSERT INTO document_subjects (document_id, mp_id)
        SELECT id, subject_mp_id FROM documents WHERE subject_mp_id IS NOT NULL
        ON CONFLICT DO NOTHING;
        ALTER TABLE documents DROP COLUMN subject_mp_id;
    END IF;
END $$;
ALTER TABLE votes ADD COLUMN IF NOT EXISTS kind TEXT;
ALTER TABLE votes DROP CONSTRAINT IF EXISTS votes_kind_check;
ALTER TABLE votes ADD CONSTRAINT votes_kind_check
    CHECK (kind IN ('standard', 'alternative'));
ALTER TABLE votes ADD COLUMN IF NOT EXISTS formulation_a TEXT;
ALTER TABLE votes ADD COLUMN IF NOT EXISTS formulation_b TEXT;
ALTER TABLE mp_votes DROP CONSTRAINT IF EXISTS mp_votes_choice_check;
ALTER TABLE mp_votes ADD CONSTRAINT mp_votes_choice_check
    CHECK (choice IN ('uz', 'pries', 'susilaike', 'nebalsavo', 'a', 'b'));

-- Embeddings: intfloat/multilingual-e5-large, 1024 dimensions, chosen on real
-- Lithuanian queries (reports/embeddings.md). Searched exactly, without
-- an index. `uv run python -m rag.embed --set-dims N` resizes the column while it
-- is empty.

-- ------------------------------------------------------------ observability

CREATE TABLE IF NOT EXISTS query_log (
    id                BIGSERIAL PRIMARY KEY,
    asked_at          TIMESTAMPTZ DEFAULT now(),
    question          TEXT NOT NULL,
    translated        TEXT,
    retrieval_mode    TEXT,          -- dense | bm25 | hybrid
    chunk_ids         BIGINT[],
    tools_called      TEXT[],
    prompt_tokens     INTEGER,
    completion_tokens INTEGER,
    cost_usd          NUMERIC(10, 6),
    latency_ms        INTEGER
);
-- How the turn ended (rag/turnlog.py: answered, refused, clarified, withheld or
-- failed; NULL before 2026-12-20, when only finished turns were logged), and what
-- each of its steps took (rag/trace.py). No question or answer text in `steps`.
ALTER TABLE query_log ADD COLUMN IF NOT EXISTS status TEXT;
ALTER TABLE query_log ADD COLUMN IF NOT EXISTS error TEXT;
ALTER TABLE query_log ADD COLUMN IF NOT EXISTS steps JSONB NOT NULL DEFAULT '[]';
CREATE INDEX IF NOT EXISTS query_log_by_time ON query_log (asked_at);

-- Conversations in the web app (api/). They are kept here, not in the browser:
-- a follow-up is read with the earlier turns and what their tools resolved
-- (rag/memory.py), and a browser that sent its own history could plant both.
-- They hold what users typed; see "Ethics and privacy" in the README.
CREATE TABLE IF NOT EXISTS conversations (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS conversations_by_time ON conversations (created_at);
CREATE TABLE IF NOT EXISTS conversation_turns (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    asked_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    question        TEXT NOT NULL,
    answer          TEXT NOT NULL DEFAULT '',
    error           TEXT,                       -- for the operator; not shown
    events          JSONB NOT NULL DEFAULT '[]', -- as rag.agent.turn yields them
    usage           JSONB NOT NULL DEFAULT '{}',
    latency_ms      INTEGER
);
CREATE INDEX IF NOT EXISTS conversation_turns_by_conversation
    ON conversation_turns (conversation_id, asked_at);
-- For the daily cost ceiling (api/limits.py) and retention (api/retention.py).
CREATE INDEX IF NOT EXISTS conversation_turns_by_time ON conversation_turns (asked_at);

-- Plain-language explanations of votes (rag/explain.py). vote_id has no foreign key
-- on purpose: an update deletes the portal's votes and loads them again, and the
-- explanations must outlive that.
CREATE TABLE IF NOT EXISTS vote_explanations (
    vote_id     BIGINT PRIMARY KEY,
    content     JSONB NOT NULL,            -- as rag.explain.explain returns it
    model       TEXT NOT NULL,
    checker     TEXT NOT NULL,             -- the model that checked the claims
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    reviewed_at TIMESTAMPTZ                -- when a person read and approved it
);

-- BM25 statistics for the lexical side of retrieval (rag/retrieval.py), rebuilt
-- after each corpus load by `uv run python -m rag.retrieval stats`.
CREATE TABLE IF NOT EXISTS lexeme_stats (
    word TEXT PRIMARY KEY,
    ndoc INTEGER NOT NULL                 -- chunks containing the lexeme
);
CREATE TABLE IF NOT EXISTS corpus_stats (
    id           BOOLEAN PRIMARY KEY DEFAULT true CHECK (id),  -- a single row
    chunks       INTEGER NOT NULL,
    avg_lexemes  DOUBLE PRECISION NOT NULL,
    refreshed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Accounts (api/accounts.py). Nothing here points at a conversation, on purpose:
-- what someone asks about parties can show their political views, so the
-- database does not record which account asked what. Secrets (session, visitor
-- and sign-in tokens) are kept only as SHA-256 hashes.
CREATE TABLE IF NOT EXISTS users (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email      TEXT UNIQUE,      -- lower case, proven by a code or the provider;
                                 -- null when the provider does not vouch for it
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE users ADD COLUMN IF NOT EXISTS is_reviewer BOOLEAN NOT NULL DEFAULT false;
CREATE INDEX IF NOT EXISTS users_by_time ON users (created_at);
CREATE TABLE IF NOT EXISTS user_identities (
    provider TEXT NOT NULL,      -- google, microsoft, facebook
    subject  TEXT NOT NULL,      -- the provider's id for the person
    user_id  UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (provider, subject)
);
CREATE INDEX IF NOT EXISTS user_identities_by_user ON user_identities (user_id);
CREATE TABLE IF NOT EXISTS user_sessions (
    token_hash BYTEA PRIMARY KEY,
    user_id    UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_by_user ON user_sessions (user_id);
CREATE INDEX IF NOT EXISTS sessions_by_expiry ON user_sessions (expires_at);
-- A code sent by email. code_hash also covers the token, which only the browser
-- that asked for the code holds, so a leaked row does not give the code away.
CREATE TABLE IF NOT EXISTS login_codes (
    token_hash BYTEA PRIMARY KEY,
    email      TEXT NOT NULL,
    code_hash  BYTEA NOT NULL,
    attempts   INTEGER NOT NULL DEFAULT 0,
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS login_codes_by_expiry ON login_codes (expires_at);
CREATE INDEX IF NOT EXISTS login_codes_by_email ON login_codes (email);
-- Questions asked without an account, counted per browser (a random cookie).
CREATE TABLE IF NOT EXISTS visitors (
    token_hash BYTEA PRIMARY KEY,
    questions  INTEGER NOT NULL,
    last_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS visitors_by_time ON visitors (last_at);

-- Pages opened, for the operator's statistics (api/stats.py). There is no
-- visitor, account or IP address here, and no cookie behind it: a row says which
-- kind of page was opened, from which page or site, and for how long.
CREATE TABLE IF NOT EXISTS page_views (
    id        UUID PRIMARY KEY,          -- made by the page, for one view only
    viewed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    page      TEXT NOT NULL,             -- home, chat, vote, …; "out": a link away
    item      TEXT,                      -- the vote, MP or party; the site for "out"
    from_page TEXT,                      -- the page of this site before it
    source    TEXT,                      -- or the site people came from
    phone     BOOLEAN NOT NULL DEFAULT false,
    seconds   INTEGER NOT NULL DEFAULT 0 -- while the page was visible
);
CREATE INDEX IF NOT EXISTS page_views_by_time ON page_views (viewed_at);
-- The tag of the link that brought someone (utm_campaign or utm_source).
ALTER TABLE page_views ADD COLUMN IF NOT EXISTS campaign TEXT;

-- How many times something happened on a day (Vilnius), and nothing else about it
-- (api/counters.py): a question refused by a limit, a button used, an error. The
-- kind 'daily' holds each finished day's totals, which outlive the rows they were
-- counted from. Nothing here is about a person, so it is never deleted.
CREATE TABLE IF NOT EXISTS counters (
    day  DATE NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    n    NUMERIC NOT NULL,
    PRIMARY KEY (day, kind, name)
);

-- Whether a reader found an answer useful. It belongs to the answer, not to a
-- person, and goes with it when that is deleted.
CREATE TABLE IF NOT EXISTS answer_feedback (
    turn_id  UUID PRIMARY KEY REFERENCES conversation_turns(id) ON DELETE CASCADE,
    useful   BOOLEAN NOT NULL,
    reason   TEXT,
    rated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS answer_feedback_by_time ON answer_feedback (rated_at);

-- What each bill text says about who submits it, as read by ingest.submitters.
-- One row per text read: 'blank' is a "Teikia" line with no name after it, 'none'
-- no such line. Both are missing data, never "submitted by nobody"; a bill
-- document with no row here has not been read. Both tables are rebuilt whole, and
-- go with the documents when ingest.bills reloads those.
CREATE TABLE IF NOT EXISTS bill_submissions (
    document_id   BIGINT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    statement     TEXT NOT NULL CHECK (statement IN ('named', 'blank', 'none')),
    unnamed_role  TEXT                        -- blank: the capacity still printed
);
-- One row per signer printed. A revision has signers of its own, so they belong to
-- a document, not to the project.
CREATE TABLE IF NOT EXISTS bill_submitters (
    document_id  BIGINT NOT NULL REFERENCES bill_submissions(document_id)
                 ON DELETE CASCADE,
    ordinal      INTEGER NOT NULL,
    printed      TEXT,                        -- the name; NULL: only a body is named
    role         TEXT,                        -- as printed: 'Seimo nariai', ...
    -- member: an MP's own signature. office: the Speaker or a deputy. body: for a
    -- committee, commission, parliamentary group or another institution.
    capacity     TEXT NOT NULL CHECK (capacity IN ('member', 'office', 'body')),
    mp_id        BIGINT REFERENCES mps(id),   -- NULL: the full name is no MP's
    withdrawn    BOOLEAN NOT NULL DEFAULT false,  -- "atsiėmė parašą"
    PRIMARY KEY (document_id, ordinal)
);
CREATE INDEX IF NOT EXISTS bill_submitters_mp ON bill_submitters (mp_id);

-- -------------------------------------------------------- promise tracker
-- rag/promises.py pairs the 2024 programme passages with bills. A row says that
-- a search, the same for every list, found a bill on the passage's subject. It
-- does not say whether the bill advances the promise or works against it, and
-- nothing here holds a verdict on a promise.
CREATE TABLE IF NOT EXISTS programme_passages (
    list_no    INTEGER NOT NULL,         -- the list's number on the ballot
    passage    INTEGER NOT NULL,         -- order on the printed page, from 0
    party      TEXT NOT NULL,            -- the list's name, as in mps.nominated_by
    page       INTEGER NOT NULL,         -- of the VRK booklet
    heading    TEXT,
    content    TEXT NOT NULL,
    source_url TEXT NOT NULL,
    PRIMARY KEY (list_no, passage)
);
-- A passage often makes several promises, so each sentence is searched alone.
CREATE TABLE IF NOT EXISTS programme_sentences (
    list_no   INTEGER NOT NULL,
    passage   INTEGER NOT NULL,
    sentence  INTEGER NOT NULL,
    content   TEXT NOT NULL,
    embedding vector NOT NULL,           -- by the model the chunks were embedded with
    PRIMARY KEY (list_no, passage, sentence),
    FOREIGN KEY (list_no, passage) REFERENCES programme_passages ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS promise_matches (
    list_no     INTEGER NOT NULL,
    passage     INTEGER NOT NULL,
    bill        TEXT NOT NULL,           -- without the version: XVP-374, not XVP-374(3)
    sentence    TEXT NOT NULL,           -- the words of the passage that matched
    bill_number TEXT NOT NULL,           -- the version whose text matched
    title       TEXT NOT NULL,
    section     TEXT,                    -- the article that matched
    excerpt     TEXT NOT NULL,           -- that article's own words
    source_url  TEXT NOT NULL,           -- the bill on e-seimas
    similarity  REAL,                    -- the three measures; NULL when a person
    coverage    REAL,                    -- made the link and the search did not
    title_words TEXT[] NOT NULL DEFAULT '{}',
    found_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- A person's check, copied from db/promise_reviews.json and never set by the
    -- search. NULL: nobody has checked. False: checked, about something else.
    related     BOOLEAN,
    reviewed_on DATE,
    reviewed_by TEXT,
    note_lt     TEXT,
    note_en     TEXT,
    PRIMARY KEY (list_no, passage, bill),
    FOREIGN KEY (list_no, passage) REFERENCES programme_passages ON DELETE CASCADE,
    CHECK ((related IS NULL) = (reviewed_on IS NULL)),
    CHECK ((related IS NULL) = (reviewed_by IS NULL)),
    CHECK (related IS NOT NULL OR similarity IS NOT NULL)
);
